"""The Status object returned by the client."""

from dataclasses import dataclass
from datetime import datetime
from typing import Any

PENDING = "pending"
PROCESSING = "processing"
DONE = "done"
FAILED = "failed"


def _parse_time(value: str | None) -> datetime | None:
    return datetime.fromisoformat(value) if value else None


@dataclass(frozen=True)
class Status:
    """The processing status of an upload.

    Attributes:
        status: ``'pending'``, ``'processing'``, ``'done'`` or ``'failed'``, as returned by the Web API.
        filename: The original filename of the upload.
        timestamp: When the file was uploaded.
        explanation: The explanation of every slide once done, otherwise None.
            (Not included in history summaries.)
        uid: The UID of the upload.
        finish_time: When processing finished (done or failed), otherwise None.
        error: Why processing failed, if it did.
    """

    status: str
    filename: str | None
    timestamp: datetime | None
    explanation: Any = None
    uid: str | None = None
    finish_time: datetime | None = None
    error: str | None = None

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> "Status":
        """Build a Status from the Web API's JSON response."""
        return cls(
            status=data["status"],
            filename=data.get("filename"),
            timestamp=_parse_time(data.get("timestamp")),
            explanation=data.get("explanation"),
            uid=data.get("uid"),
            finish_time=_parse_time(data.get("finish_time")),
            error=data.get("error"),
        )

    def is_done(self) -> bool:
        """Whether the upload has been processed and the explanation is available."""
        return self.status == DONE

    def is_pending(self) -> bool:
        """Whether the upload is still waiting to be processed."""
        return self.status == PENDING

    def is_processing(self) -> bool:
        """Whether the Explainer is working on the upload right now."""
        return self.status == PROCESSING

    def is_failed(self) -> bool:
        """Whether processing failed (see ``error``)."""
        return self.status == FAILED

    def is_finished(self) -> bool:
        """Whether processing has ended, successfully or not."""
        return self.status in (DONE, FAILED)
