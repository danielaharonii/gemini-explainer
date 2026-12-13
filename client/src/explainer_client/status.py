"""The Status object returned by ``ExplainerClient.status``."""

from dataclasses import dataclass
from datetime import datetime
from typing import Any

DONE = "done"
PENDING = "pending"


@dataclass(frozen=True)
class Status:
    """The processing status of an upload.

    Attributes:
        status: ``'done'`` or ``'pending'``, as returned by the Web API.
        filename: The original filename of the upload.
        timestamp: When the file was uploaded.
        explanation: The explanation of every slide once done, otherwise None.
    """

    status: str
    filename: str | None
    timestamp: datetime | None
    explanation: Any

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> "Status":
        """Build a Status from the Web API's JSON response."""
        timestamp = data.get("timestamp")
        return cls(
            status=data["status"],
            filename=data.get("filename"),
            timestamp=datetime.fromisoformat(timestamp) if timestamp else None,
            explanation=data.get("explanation"),
        )

    def is_done(self) -> bool:
        """Whether the upload has been processed and the explanation is available."""
        return self.status == DONE

    def is_pending(self) -> bool:
        """Whether the upload is still waiting to be processed."""
        return self.status == PENDING
