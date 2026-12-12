"""Helpers for cleaning up text extracted from PowerPoint slides."""

import re
import unicodedata

# Characters PowerPoint and copy-pasted content tend to leave behind.
_INVISIBLE_CHARS = dict.fromkeys(map(ord, "​‌‍⁠﻿­"))
_LINE_BREAK_CHARS = re.compile(r"[\x0b\x0c  \r]")
_HORIZONTAL_WHITESPACE = re.compile(r"[^\S\n]+")


def sanitize_text(text: str) -> str:
    """Normalize whitespace and formatting quirks in slide text.

    - Normalizes Unicode (e.g. non-breaking spaces become regular spaces).
    - Removes invisible characters such as zero-width spaces.
    - Converts PowerPoint's vertical-tab line breaks into real newlines.
    - Collapses runs of spaces/tabs and strips every line.
    - Drops empty lines.

    Args:
        text: Raw text as returned by python-pptx.

    Returns:
        Clean text, or an empty string if nothing meaningful is left.
    """
    if not text:
        return ""

    text = unicodedata.normalize("NFKC", text)
    text = text.translate(_INVISIBLE_CHARS)
    text = _LINE_BREAK_CHARS.sub("\n", text)

    lines = (_HORIZONTAL_WHITESPACE.sub(" ", line).strip() for line in text.split("\n"))
    return "\n".join(line for line in lines if line)
