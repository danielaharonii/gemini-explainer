"""Unit tests for text sanitization."""

import pytest

from explainer.text_utils import sanitize_text


@pytest.mark.parametrize(
    ("raw", "expected"),
    [
        ("", ""),
        ("   \n\t  ", ""),
        ("hello   world", "hello world"),
        ("tab\tseparated", "tab separated"),
        ("non breaking", "non breaking"),
        ("zero​width", "zerowidth"),
        ("line one\x0bline two", "line one\nline two"),
        ("windows\r\nline", "windows\nline"),
        ("  a  \n\n\n  b  ", "a\nb"),
    ],
)
def test_sanitize_text(raw: str, expected: str) -> None:
    assert sanitize_text(raw) == expected
