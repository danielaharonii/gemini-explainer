"""The end-to-end flow: presentation in, JSON file of explanations out."""

import asyncio
import json
import logging
from dataclasses import asdict, dataclass, replace
from pathlib import Path

from explainer.gemini_client import ExplanationError, GeminiExplainer
from explainer.pptx_parser import Slide, extract_slides
from explainer.prompts import build_prompt

logger = logging.getLogger(__name__)


@dataclass(frozen=True)
class SlideExplanation:
    """The result for a single slide. Exactly one of ``explanation`` / ``error`` is set."""

    slide_number: int
    title: str
    content: str
    explanation: str | None = None
    error: str | None = None


async def _explain_slide(slide: Slide, explainer: GeminiExplainer, presentation_name: str) -> SlideExplanation:
    """Explain one slide, turning any failure into an error entry instead of crashing the run."""
    result = SlideExplanation(slide_number=slide.number, title=slide.title, content=slide.body)
    try:
        explanation = await explainer.explain(build_prompt(slide, presentation_name))
    except ExplanationError as error:
        logger.error("Slide %d failed: %s", slide.number, error)
        return replace(result, error=str(error))
    except Exception:  # Defensive: one bad slide must never abort the whole run.
        logger.exception("Slide %d failed with an unexpected error", slide.number)
        return replace(result, error="Unexpected error, see log")

    logger.info("Slide %d explained", slide.number)
    return replace(result, explanation=explanation)


async def explain_slides(
    slides: list[Slide], explainer: GeminiExplainer, presentation_name: str
) -> list[SlideExplanation]:
    """Explain all slides concurrently. Results keep the original slide order."""
    tasks = (_explain_slide(slide, explainer, presentation_name) for slide in slides)
    return list(await asyncio.gather(*tasks))


def default_output_path(pptx_path: Path, output_dir: Path | None = None) -> Path:
    """Output path: same base name as the presentation, with a .json extension."""
    directory = output_dir if output_dir is not None else pptx_path.parent
    return directory / f"{pptx_path.stem}.json"


def save_explanations(explanations: list[SlideExplanation], output_path: Path) -> None:
    """Write the explanations to a JSON file (UTF-8, pretty-printed)."""
    output_path.parent.mkdir(parents=True, exist_ok=True)
    payload = [asdict(explanation) for explanation in explanations]
    output_path.write_text(json.dumps(payload, indent=2, ensure_ascii=False), encoding="utf-8")


async def explain_presentation(
    pptx_path: str | Path, explainer: GeminiExplainer, output_dir: str | Path | None = None
) -> Path:
    """Run the full flow for one presentation.

    Args:
        pptx_path: Path to the .pptx file.
        explainer: Configured Gemini explainer.
        output_dir: Where to write the JSON. Defaults to the presentation's folder.

    Returns:
        Path of the JSON file that was written.
    """
    pptx_path = Path(pptx_path)
    slides = extract_slides(pptx_path)
    logger.info("Found %d slide(s) with text in %s", len(slides), pptx_path.name)

    explanations = await explain_slides(slides, explainer, pptx_path.stem)

    output_path = default_output_path(pptx_path, Path(output_dir) if output_dir else None)
    save_explanations(explanations, output_path)

    failed = sum(1 for explanation in explanations if explanation.error)
    logger.info("Saved %d explanation(s) to %s (%d failed)", len(explanations), output_path, failed)
    return output_path
