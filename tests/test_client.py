"""Tests for the Python client against a live Web API server."""

import uuid
from datetime import datetime, timezone
from pathlib import Path

import pytest
from sqlalchemy import select
from sqlalchemy.orm import sessionmaker

from db import Upload, UploadStatus
from explainer_client import (
    ExplainerClient,
    ExplainerClientError,
    Status,
    UploadFailedError,
    UploadNotFoundError,
    UserNotFoundError,
)
from tests.conftest import DEMO_PPTX, free_port, get_upload, set_status

EMAIL = "student@gmail.com"


def test_upload_returns_uid(client: ExplainerClient) -> None:
    uid = client.upload(DEMO_PPTX)

    assert isinstance(uid, str) and len(uid) == 32


def test_upload_with_email(client: ExplainerClient, session_factory: sessionmaker) -> None:
    uid = client.upload(DEMO_PPTX, email=EMAIL)

    with session_factory() as session:
        upload = session.scalar(select(Upload).where(Upload.uid == uuid.UUID(uid)))
        assert upload.user.email == EMAIL


def test_upload_with_invalid_email_raises(client: ExplainerClient) -> None:
    with pytest.raises(ExplainerClientError) as error:
        client.upload(DEMO_PPTX, email="not-an-email")
    assert error.value.status_code == 400


def test_upload_of_missing_file_raises(client: ExplainerClient, tmp_path: Path) -> None:
    with pytest.raises(FileNotFoundError):
        client.upload(tmp_path / "missing.pptx")


def test_upload_error_response_raises(client: ExplainerClient, tmp_path: Path) -> None:
    not_pptx = tmp_path / "notes.txt"
    not_pptx.write_text("hello")

    with pytest.raises(ExplainerClientError) as error:
        client.upload(not_pptx)
    assert error.value.status_code == 400


def test_status_returns_status_object(client: ExplainerClient) -> None:
    uid = client.upload(DEMO_PPTX)

    status = client.status(uid)

    assert isinstance(status, Status)
    assert status.uid == uid
    assert status.status == "pending" and status.is_pending() and not status.is_done()
    assert status.filename == DEMO_PPTX.name
    assert isinstance(status.timestamp, datetime)
    assert status.finish_time is None and status.explanation is None


def test_status_of_unknown_uid_raises(client: ExplainerClient) -> None:
    with pytest.raises(UploadNotFoundError) as error:
        client.status("0" * 32)
    assert error.value.status_code == 404


def test_status_by_filename(client: ExplainerClient) -> None:
    client.upload(DEMO_PPTX, email=EMAIL)
    latest = client.upload(DEMO_PPTX, email=EMAIL)

    status = client.status_by_filename(DEMO_PPTX.name, EMAIL)

    assert status.uid == latest


def test_status_by_unknown_filename_raises(client: ExplainerClient) -> None:
    client.upload(DEMO_PPTX, email=EMAIL)

    with pytest.raises(UploadNotFoundError):
        client.status_by_filename("other.pptx", EMAIL)


def test_history(client: ExplainerClient) -> None:
    first = client.upload(DEMO_PPTX, email=EMAIL)
    second = client.upload(DEMO_PPTX, email=EMAIL)

    history = client.history(EMAIL)

    assert [item.uid for item in history] == [second, first]
    assert all(isinstance(item, Status) and item.is_pending() for item in history)


def test_history_of_unknown_email_raises(client: ExplainerClient) -> None:
    with pytest.raises(UserNotFoundError):
        client.history("nobody@gmail.com")


def test_unreachable_server_raises() -> None:
    with ExplainerClient(f"http://127.0.0.1:{free_port()}", timeout=2) as client:
        with pytest.raises(ExplainerClientError):
            client.status("0" * 32)


def test_wait_until_done_times_out(client: ExplainerClient) -> None:
    uid = client.upload(DEMO_PPTX)  # No Explainer is running, so it stays pending.

    with pytest.raises(TimeoutError):
        client.wait_until_done(uid, timeout=0.3, poll_interval=0.1)


def test_wait_until_done_raises_when_upload_failed(client: ExplainerClient, session_factory: sessionmaker) -> None:
    uid = client.upload(DEMO_PPTX)
    set_status(session_factory, get_upload(session_factory, uid).uid, UploadStatus.FAILED, error="Broken file")

    with pytest.raises(UploadFailedError, match="Broken file"):
        client.wait_until_done(uid, timeout=5, poll_interval=0.1)


def test_status_from_dict() -> None:
    status = Status.from_dict({
        "uid": "abc",
        "status": "done",
        "filename": "a.pptx",
        "timestamp": "2026-12-13T09:40:05+00:00",
        "finish_time": "2026-12-13T09:40:09+00:00",
        "error": None,
        "explanation": [{"slide_number": 1}],
    })

    assert status.is_done() and status.is_finished() and not status.is_pending()
    assert status.timestamp == datetime(2026, 12, 13, 9, 40, 5, tzinfo=timezone.utc)
    assert status.finish_time == datetime(2026, 12, 13, 9, 40, 9, tzinfo=timezone.utc)
    assert status.explanation == [{"slide_number": 1}]


def test_web_api_writes_log_file(client: ExplainerClient, tmp_path: Path, restore_logging: None) -> None:
    from web_api.logging_setup import configure_logging

    handlers = configure_logging(tmp_path / "logs")
    uid = client.upload(DEMO_PPTX)
    client.status(uid)
    for handler in handlers:
        handler.flush()

    log_text = (tmp_path / "logs" / "web_api" / "web_api.log").read_text(encoding="utf-8")
    assert f"Upload saved: uid={uid}" in log_text
    assert "POST /upload" in log_text  # Flask's own request log.
    assert "\x1b[" not in log_text  # No terminal color codes in the file.
