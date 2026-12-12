"""Extract text content from PowerPoint (.pptx) presentations."""

from dataclasses import dataclass
from pathlib import Path
from typing import Iterable, Iterator

from pptx import Presentation
from pptx.enum.shapes import MSO_SHAPE_TYPE
from pptx.shapes.base import BaseShape

from explainer.text_utils import sanitize_text


@dataclass(frozen=True)
class Slide:
    """The text content of a single slide.

    Attributes:
        number: 1-based position of the slide in the presentation.
        title: The slide's title, or an empty string if it has none.
        body: All other text on the slide, one text block per line.
    """

    number: int
    title: str
    body: str

    @property
    def has_text(self) -> bool:
        """Whether the slide contains any text at all."""
        return bool(self.title or self.body)


def _iter_shape_texts(shapes: Iterable[BaseShape]) -> Iterator[str]:
    """Yield the raw text of every text-bearing shape, including grouped shapes and tables."""
    for shape in shapes:
        if shape.shape_type == MSO_SHAPE_TYPE.GROUP:
            yield from _iter_shape_texts(shape.shapes)
        elif shape.has_text_frame:
            yield shape.text_frame.text
        elif getattr(shape, "has_table", False) and shape.has_table:
            for row in shape.table.rows:
                yield " | ".join(cell.text for cell in row.cells)


def _parse_slide(number: int, pptx_slide) -> Slide:
    """Build a Slide from a python-pptx slide object."""
    title_shape = pptx_slide.shapes.title
    title = sanitize_text(title_shape.text_frame.text) if title_shape is not None else ""

    # python-pptx creates a new proxy object on every access, so compare by shape id.
    title_id = title_shape.shape_id if title_shape is not None else None
    body_shapes = [shape for shape in pptx_slide.shapes if shape.shape_id != title_id]
    body_parts = (sanitize_text(text) for text in _iter_shape_texts(body_shapes))
    body = "\n".join(part for part in body_parts if part)

    return Slide(number=number, title=title, body=body)


def extract_slides(pptx_path: str | Path) -> list[Slide]:
    """Extract the text of every slide that contains text.

    Slides without any text are skipped.

    Args:
        pptx_path: Path to a .pptx file.

    Returns:
        The text-bearing slides, in presentation order.

    Raises:
        FileNotFoundError: If the file does not exist.
        ValueError: If the file is not a .pptx file.
    """
    path = Path(pptx_path)
    if not path.is_file():
        raise FileNotFoundError(f"Presentation not found: {path}")
    if path.suffix.lower() != ".pptx":
        raise ValueError(f"Expected a .pptx file, got: {path.name}")

    presentation = Presentation(str(path))
    slides = (_parse_slide(number, slide) for number, slide in enumerate(presentation.slides, start=1))
    return [slide for slide in slides if slide.has_text]
