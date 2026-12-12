"""Unit tests for slide text extraction."""

from pathlib import Path

import pytest

from explainer.pptx_parser import extract_slides


def test_skips_slides_without_text(demo_pptx: Path) -> None:
    numbers = [slide.number for slide in extract_slides(demo_pptx)]
    assert numbers == [1, 2, 3, 5, 6]


def test_extracts_title_and_body(demo_pptx: Path) -> None:
    functions_slide = extract_slides(demo_pptx)[1]
    assert functions_slide.title == "Functions"
    assert "Defined with the def keyword" in functions_slide.body


def test_sanitizes_messy_whitespace(demo_pptx: Path) -> None:
    recursion_slide = extract_slides(demo_pptx)[2]
    assert recursion_slide.title == "Introduction to Recursion"
    assert recursion_slide.body.splitlines() == [
        "A function that calls itself.",
        "Base case and recursive case.",
        "Example: factorial(n) = n * factorial(n - 1)",
    ]


def test_extracts_table_text(demo_pptx: Path) -> None:
    table_slide = extract_slides(demo_pptx)[3]
    assert "Binary search | O(log n)" in table_slide.body


def test_extracts_grouped_shape_text(demo_pptx: Path) -> None:
    group_slide = extract_slides(demo_pptx)[4]
    assert group_slide.body.splitlines() == ["main()", "factorial(3)", "factorial(2)"]


def test_missing_file_raises(tmp_path: Path) -> None:
    with pytest.raises(FileNotFoundError):
        extract_slides(tmp_path / "nope.pptx")


def test_wrong_extension_raises(tmp_path: Path) -> None:
    not_pptx = tmp_path / "notes.txt"
    not_pptx.write_text("hello")
    with pytest.raises(ValueError):
        extract_slides(not_pptx)
