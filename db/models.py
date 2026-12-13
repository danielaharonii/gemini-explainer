"""The ORM: the ``users`` and ``uploads`` tables.

Only generic SQLAlchemy types (``String``, ``DateTime``, ``Uuid``...) are used, so
the schema works on any database, not just SQLite.
"""

import enum
import json
import uuid
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any, Optional

from sqlalchemy import CheckConstraint, DateTime, Enum, ForeignKey, String, Text, Uuid
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column, relationship
from sqlalchemy.types import TypeDecorator

from db import config

UPLOAD_SUFFIX = ".pptx"
OUTPUT_SUFFIX = ".json"


def utc_now() -> datetime:
    """The current time in UTC."""
    return datetime.now(timezone.utc)


class UTCDateTime(TypeDecorator):
    """A DateTime column that always stores UTC and always returns timezone-aware values.

    SQLite has no real date type and drops the timezone, so times are stored as
    naive UTC and the timezone is put back when they are read.
    """

    impl = DateTime
    cache_ok = True

    def process_bind_param(self, value: datetime | None, dialect) -> datetime | None:
        if value is None or value.tzinfo is None:
            return value
        return value.astimezone(timezone.utc).replace(tzinfo=None)

    def process_result_value(self, value: datetime | None, dialect) -> datetime | None:
        return value.replace(tzinfo=timezone.utc) if value is not None else None


class UploadStatus(str, enum.Enum):
    """Where an upload is in its life cycle."""

    PENDING = "pending"        # Saved by the Web API, waiting for the Explainer.
    PROCESSING = "processing"  # The Explainer is working on it right now.
    DONE = "done"              # Explained successfully; the output file is ready.
    FAILED = "failed"          # Could not be explained; see ``error_message``.


FINISHED_STATUSES = (UploadStatus.DONE, UploadStatus.FAILED)


class Base(DeclarativeBase):
    """Base class of all ORM classes."""


class User(Base):
    """A person who uploads files for explanation."""

    __tablename__ = "users"
    __table_args__ = (
        CheckConstraint("email = lower(email)", name="ck_users_email_lowercase"),
        CheckConstraint("email LIKE '%_@_%'", name="ck_users_email_format"),
    )

    id: Mapped[int] = mapped_column(primary_key=True)
    email: Mapped[str] = mapped_column(String(254), unique=True, nullable=False)

    # Deleting a user deletes all their uploads (in the ORM and, via ON DELETE CASCADE, in the DB).
    uploads: Mapped[list["Upload"]] = relationship(
        back_populates="user",
        cascade="all, delete-orphan",
        passive_deletes=True,
        order_by="Upload.upload_time",
    )

    def __repr__(self) -> str:
        return f"User(id={self.id}, email={self.email!r})"


class Upload(Base):
    """A file uploaded for explanation, with metadata about its processing."""

    __tablename__ = "uploads"
    __table_args__ = (
        CheckConstraint("length(filename) > 0", name="ck_uploads_filename_not_empty"),
        # finish_time is set exactly when the upload is finished (done or failed).
        CheckConstraint(
            "(status IN ('done', 'failed') AND finish_time IS NOT NULL)"
            " OR (status NOT IN ('done', 'failed') AND finish_time IS NULL)",
            name="ck_uploads_finish_time_matches_status",
        ),
        CheckConstraint("finish_time IS NULL OR finish_time >= upload_time", name="ck_uploads_finish_after_upload"),
        # Failed uploads must say why; other uploads have no error.
        CheckConstraint(
            "(status = 'failed' AND error_message IS NOT NULL) OR (status != 'failed' AND error_message IS NULL)",
            name="ck_uploads_error_only_when_failed",
        ),
    )

    id: Mapped[int] = mapped_column(primary_key=True)
    uid: Mapped[uuid.UUID] = mapped_column(Uuid, unique=True, nullable=False, default=uuid.uuid4)
    filename: Mapped[str] = mapped_column(String(255), nullable=False)
    upload_time: Mapped[datetime] = mapped_column(UTCDateTime, nullable=False, default=utc_now)
    finish_time: Mapped[Optional[datetime]] = mapped_column(UTCDateTime)
    status: Mapped[UploadStatus] = mapped_column(
        Enum(
            UploadStatus,
            name="upload_status",
            native_enum=False,
            length=20,
            create_constraint=True,
            validate_strings=True,
            values_callable=lambda statuses: [status.value for status in statuses],
        ),
        nullable=False,
        default=UploadStatus.PENDING,
        index=True,
    )
    error_message: Mapped[Optional[str]] = mapped_column(Text)
    user_id: Mapped[Optional[int]] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"), index=True)

    user: Mapped[Optional["User"]] = relationship(back_populates="uploads")

    def __repr__(self) -> str:
        return f"Upload(id={self.id}, uid={self.uid}, filename={self.filename!r}, status={self.status})"

    @property
    def upload_path(self) -> Path:
        """Where the uploaded file is stored: ``uploads/<uid>.pptx``."""
        return config.uploads_dir() / f"{self.uid.hex}{UPLOAD_SUFFIX}"

    @property
    def output_path(self) -> Path:
        """Where the explanation is (or will be) stored: ``outputs/<uid>.json``."""
        return config.outputs_dir() / f"{self.uid.hex}{OUTPUT_SUFFIX}"

    @property
    def is_anonymous(self) -> bool:
        """Whether the upload was made without an email."""
        return self.user_id is None

    @property
    def is_finished(self) -> bool:
        """Whether processing has ended, successfully or not."""
        return self.status in FINISHED_STATUSES

    @property
    def processing_time(self) -> Optional[timedelta]:
        """How long it took from upload until processing finished, if it has."""
        if self.finish_time is None:
            return None
        return self.finish_time - self.upload_time

    def mark_processing(self) -> None:
        """The Explainer started working on this upload."""
        self.status = UploadStatus.PROCESSING

    def mark_done(self) -> None:
        """The explanation was saved successfully."""
        self.status = UploadStatus.DONE
        self.finish_time = utc_now()
        self.error_message = None

    def mark_failed(self, error_message: str) -> None:
        """Processing failed; keep the reason so it is easy to see later."""
        self.status = UploadStatus.FAILED
        self.finish_time = utc_now()
        self.error_message = error_message or "Unknown error"

    def load_explanation(self) -> Any | None:
        """The explanation JSON from the output file, or None if it isn't available."""
        if self.status != UploadStatus.DONE:
            return None
        try:
            return json.loads(self.output_path.read_text(encoding="utf-8"))
        except FileNotFoundError:
            return None
