"""Saving uploaded files to disk."""

import os
import re
from pathlib import Path

from werkzeug.datastructures import FileStorage

FALLBACK_FILENAME = "presentation.pptx"
# Characters that are not allowed in file names on Windows, plus control characters.
_UNSAFE_FILENAME_CHARS = re.compile(r'[<>:"/\\|?*\x00-\x1f]')


class EmptyFileError(ValueError):
    """Raised when an uploaded file has no content."""


def clean_filename(filename: str) -> str:
    """Make a user-supplied filename safe to store and show, keeping it readable.

    Drops any directory part, removes characters that are invalid in file names,
    and keeps non-English letters (e.g. Hebrew).
    """
    name = Path(filename.replace("\\", "/")).name
    name = _UNSAFE_FILENAME_CHARS.sub("", name).strip(" .")
    return name or FALLBACK_FILENAME


def save_file(file: FileStorage, path: Path) -> None:
    """Save an uploaded file to ``path``.

    The file is written under a temporary name and then renamed, so nobody ever
    sees a half-written file.

    Raises:
        EmptyFileError: If the file is empty (nothing is saved).
    """
    path.parent.mkdir(parents=True, exist_ok=True)
    temp_path = path.with_name(f".{path.name}.part")
    file.save(temp_path)
    if temp_path.stat().st_size == 0:
        temp_path.unlink()
        raise EmptyFileError("The uploaded file is empty")
    os.replace(temp_path, path)
