"""Tests for the Python client against a live Web API server."""

from datetime import datetime, timezone
from pathlib import Path

import pytest

from explainer_client import ExplainerClient, ExplainerClientError, Status, UploadNotFoundError
from tests.conftest import DEMO_PPTX, free_port


def test_upload_returns_uid(client: ExplainerClient) -> None:
    uid = client.upload(DEMO_PPTX)

    assert isinstance(uid, str) and len(uid) == 32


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
    assert status.status == "pending" and status.is_pending() and not status.is_done()
    assert status.filename == DEMO_PPTX.name
    assert isinstance(status.timestamp, datetime)
    assert status.explanation is None


def test_status_of_unknown_uid_raises(client: ExplainerClient) -> None:
    with pytest.raises(UploadNotFoundError) as error:
        client.status("0" * 32)
    assert error.value.status_code == 404


def test_unreachable_server_raises() -> None:
    with ExplainerClient(f"http://127.0.0.1:{free_port()}", timeout=2) as client:
        with pytest.raises(ExplainerClientError):
            client.status("0" * 32)


def test_wait_until_done_times_out(client: ExplainerClient) -> None:
    uid = client.upload(DEMO_PPTX)  # No Explainer is running, so it stays pending.

    with pytest.raises(TimeoutError):
        client.wait_until_done(uid, timeout=0.3, poll_interval=0.1)


def test_status_from_dict() -> None:
    status = Status.from_dict({
        "status": "done",
        "filename": "a.pptx",
        "timestamp": "2026-12-13T09:40:05+00:00",
        "explanation": [{"slide_number": 1}],
    })

    assert status.is_done() and not status.is_pending()
    assert status.timestamp == datetime(2026, 12, 13, 9, 40, 5, tzinfo=timezone.utc)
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
