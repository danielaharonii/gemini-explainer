"""Generate demo/demo_presentation.pptx, the presentation used by the tests.

It deliberately includes the edge cases the explainer must handle:
an empty slide (must be skipped), messy whitespace (must be sanitized),
a table and grouped shapes (their text must be extracted).

Usage:
    python scripts/create_demo_presentation.py
"""

from pathlib import Path

from pptx import Presentation
from pptx.util import Inches

OUTPUT_PATH = Path(__file__).resolve().parent.parent / "demo" / "demo_presentation.pptx"

TITLE_ONLY_LAYOUT = 5
TITLE_AND_CONTENT_LAYOUT = 1
TITLE_LAYOUT = 0
BLANK_LAYOUT = 6


def add_bullet_slide(presentation, title: str, bullets: list[str]) -> None:
    slide = presentation.slides.add_slide(presentation.slide_layouts[TITLE_AND_CONTENT_LAYOUT])
    slide.shapes.title.text = title
    body = slide.placeholders[1].text_frame
    body.text = bullets[0]
    for bullet in bullets[1:]:
        body.add_paragraph().text = bullet


def build_presentation() -> Presentation:
    presentation = Presentation()

    title_slide = presentation.slides.add_slide(presentation.slide_layouts[TITLE_LAYOUT])
    title_slide.shapes.title.text = "Introduction to Python Programming"
    title_slide.placeholders[1].text = "Lecture 3: Functions and Recursion"

    add_bullet_slide(presentation, "Functions", [
        "A reusable block of code that performs a task",
        "Defined with the def keyword",
        "Can take parameters and return a value",
    ])

    # Messy whitespace on purpose: tabs, double spaces, non-breaking and zero-width spaces.
    add_bullet_slide(presentation, "  Introduction   to Recursion ", [
        "A function\tthat   calls itself.​",
        "   Base case and recursive case.   ",
        "Example: factorial(n) = n * factorial(n - 1)",
    ])

    presentation.slides.add_slide(presentation.slide_layouts[BLANK_LAYOUT])  # No text: must be skipped.

    table_slide = presentation.slides.add_slide(presentation.slide_layouts[TITLE_ONLY_LAYOUT])
    table_slide.shapes.title.text = "Big-O Complexity"
    rows = [("Algorithm", "Complexity"), ("Linear search", "O(n)"), ("Binary search", "O(log n)")]
    table = table_slide.shapes.add_table(len(rows), 2, Inches(1), Inches(2), Inches(8), Inches(2)).table
    for row_index, row in enumerate(rows):
        for col_index, value in enumerate(row):
            table.cell(row_index, col_index).text = value

    group_slide = presentation.slides.add_slide(presentation.slide_layouts[TITLE_ONLY_LAYOUT])
    group_slide.shapes.title.text = "The Call Stack"
    group = group_slide.shapes.add_group_shape()
    for index, text in enumerate(["main()", "factorial(3)", "factorial(2)"]):
        box = group.shapes.add_textbox(Inches(1), Inches(2 + index), Inches(4), Inches(0.8))
        box.text_frame.text = text

    return presentation


def main() -> None:
    OUTPUT_PATH.parent.mkdir(parents=True, exist_ok=True)
    build_presentation().save(str(OUTPUT_PATH))
    print(f"Saved {OUTPUT_PATH}")


if __name__ == "__main__":
    main()
