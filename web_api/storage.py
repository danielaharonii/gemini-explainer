"""Saving uploads and looking them up by UID in the shared folders.

Shared-folder interface (must match the Explainer):
    upload:  uploads/<timestamp>_<uid>_<original filename>
    output:  outputs/<timestamp>_<uid>_<original filename stem>.json

The timestamp and UID contain no underscores, so the original filename can be
recovered exactly - even if it contains underscores itself.
"""

import json
import os
import re
import uuid
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from werkzeug.datastructures import FileStorage

TIMESTAMP_FORMAT = "%Y%m%dT%H%M%SZ"
TEMP_FILE_PREFIX = "."
FALLBACK_FILENAME = "presentation.pptx"
# Characters that are not allowed in file names on Windows, plus control characters.
_UNSAFE_FILENAME_CHARS = re.compile(r'[<>:"/\\|?*\x00-\x1f]')


class EmptyFileError(ValueError):
    """Raised when an uploaded file has no content."""


@dataclass(frozen=True)
class Upload:
    """An uploaded file and the details encoded in its stored name."""

    uid: str
    timestamp: datetime
    filename: str
    path: Path


def clean_filename(filename: str) -> str:
    """Make a user-supplied filename safe to store, keeping it readable.

    Drops any directory part (prevents path traversal), removes characters
    that are invalid in file names, and keeps non-English letters (e.g. Hebrew).
    """
    name = Path(filename.replace("\\", "/")).name
    name = _UNSAFE_FILENAME_CHARS.sub("", name).strip(" .")
    return name or FALLBACK_FILENAME


def normalize_uid(uid: str) -> str | None:
    """Return the UID in canonical form (32 hex characters), or None if it isn't a valid UID."""
    try:
        return uuid.UUID(uid.strip()).hex
    except (ValueError, AttributeError):
        return None


def _parse_stored_name(path: Path) -> Upload | None:
    """Recover the upload details from a stored file name, or None if it doesn't match the format."""
    parts = path.name.split("_", 2)
    if len(parts) != 3:
        return None
    timestamp_text, uid, filename = parts
    try:
        timestamp = datetime.strptime(timestamp_text, TIMESTAMP_FORMAT).replace(tzinfo=timezone.utc)
    except ValueError:
        return None
    return Upload(uid=uid, timestamp=timestamp, filename=filename, path=path)


class UploadStore:
    """Reads and writes uploads and outputs in the shared folders."""

    def __init__(self, uploads_dir: Path, outputs_dir: Path) -> None:
        self.uploads_dir = uploads_dir
        self.outputs_dir = outputs_dir
        self.uploads_dir.mkdir(parents=True, exist_ok=True)
        self.outputs_dir.mkdir(parents=True, exist_ok=True)

    def save(self, file: FileStorage) -> Upload:
        """Store an uploaded file under a new UID and return its details.

        The file is written under a temporary name and then renamed, so the
        Explainer never picks up a half-written upload.

        Raises:
            EmptyFileError: If the file is empty.
        """
        uid = uuid.uuid4().hex
        timestamp = datetime.now(timezone.utc).replace(microsecond=0)
        filename = clean_filename(file.filename or "")
        final_path = self.uploads_dir / f"{timestamp.strftime(TIMESTAMP_FORMAT)}_{uid}_{filename}"
        temp_path = self.uploads_dir / f"{TEMP_FILE_PREFIX}{final_path.name}.part"

        file.save(temp_path)
        if temp_path.stat().st_size == 0:
            temp_path.unlink()
            raise EmptyFileError("The uploaded file is empty")
        os.replace(temp_path, final_path)
        return Upload(uid=uid, timestamp=timestamp, filename=filename, path=final_path)

    def find(self, uid: str) -> Upload | None:
        """Find an upload by its UID. Returns None if there is no such upload."""
        normalized = normalize_uid(uid)
        if normalized is None:
            return None
        for path in self.uploads_dir.glob(f"*_{normalized}_*"):
            if not path.name.startswith(TEMP_FILE_PREFIX):
                upload = _parse_stored_name(path)
                if upload is not None:
                    return upload
        return None

    def output_path(self, upload: Upload) -> Path:
        """Where the Explainer saves the explanation of an upload."""
        return self.outputs_dir / f"{upload.path.stem}.json"

    def load_explanation(self, upload: Upload) -> Any | None:
        """The parsed explanation JSON of an upload, or None if it hasn't been processed yet."""
        output_path = self.output_path(upload)
        try:
            return json.loads(output_path.read_text(encoding="utf-8"))
        except FileNotFoundError:
            return None
