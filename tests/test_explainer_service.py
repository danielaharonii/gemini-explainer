"""Tests for the Explainer service, which takes its work from the DB."""

import asyncio
import json
from types import SimpleNamespace

import pytest
from sqlalchemy.orm import sessionmaker

from db import UploadStatus
from explainer import service as service_module
from explainer.logging_setup import configure_logging
from explainer.service import ExplainerService
from tests.conftest import DEMO_TEXT_SLIDES, SystemDirs, add_upload, get_upload, set_status


def run_once(service: ExplainerService) -> int:
    return asyncio.run(service.run_once())


def test_processes_pending_upload(explainer_service: ExplainerService, session_factory: sessionmaker) -> None:
    upload = add_upload(session_factory)

    assert run_once(explainer_service) == 1

    stored = get_upload(session_factory, upload.uid)
    assert stored.status == UploadStatus.DONE
    assert stored.finish_time is not None and stored.finish_time >= stored.upload_time
    assert stored.error_message is None
    explanations = json.loads(stored.output_path.read_text(encoding="utf-8"))
    assert len(explanations) == DEMO_TEXT_SLIDES


def test_output_file_is_named_by_uid(
    explainer_service: ExplainerService, session_factory: sessionmaker, system_dirs: SystemDirs
) -> None:
    upload = add_upload(session_factory, filename="My Lecture.pptx")

    run_once(explainer_service)

    assert [path.name for path in system_dirs.outputs.iterdir()] == [f"{upload.uid.hex}.json"]


def test_only_processes_pending_uploads(
    explainer_service: ExplainerService, session_factory: sessionmaker, fake_gemini: SimpleNamespace
) -> None:
    done = add_upload(session_factory, filename="done.pptx")
    failed = add_upload(session_factory, filename="failed.pptx")
    set_status(session_factory, done.uid, UploadStatus.DONE)
    set_status(session_factory, failed.uid, UploadStatus.FAILED, error="old error")

    assert run_once(explainer_service) == 0
    assert fake_gemini.aio.models.prompts == []


def test_does_not_process_the_same_upload_twice(
    explainer_service: ExplainerService, session_factory: sessionmaker, fake_gemini: SimpleNamespace
) -> None:
    add_upload(session_factory)
    run_once(explainer_service)
    requests_after_first_run = len(fake_gemini.aio.models.prompts)

    assert run_once(explainer_service) == 0
    assert len(fake_gemini.aio.models.prompts) == requests_after_first_run

    add_upload(session_factory, filename="new.pptx")
    assert run_once(explainer_service) == 1


def test_status_is_processing_while_explaining(
    explainer_service: ExplainerService, session_factory: sessionmaker, monkeypatch: pytest.MonkeyPatch
) -> None:
    upload = add_upload(session_factory)
    seen_statuses = []
    real_explain = service_module.explain_to_file

    async def spy(*args, **kwargs):
        seen_statuses.append(get_upload(session_factory, upload.uid).status)
        return await real_explain(*args, **kwargs)

    monkeypatch.setattr(service_module, "explain_to_file", spy)
    run_once(explainer_service)

    assert seen_statuses == [UploadStatus.PROCESSING]


def test_broken_file_fails_with_error_message(
    explainer_service: ExplainerService, session_factory: sessionmaker
) -> None:
    broken = add_upload(session_factory, filename="broken.pptx", with_file=False)
    broken.upload_path.write_bytes(b"this is not a real pptx")
    good = add_upload(session_factory, filename="good.pptx")

    assert run_once(explainer_service) == 1

    stored = get_upload(session_factory, broken.uid)
    assert stored.status == UploadStatus.FAILED
    assert stored.error_message and stored.finish_time is not None
    assert get_upload(session_factory, good.uid).status == UploadStatus.DONE
    assert explainer_service.find_pending_uploads() == []  # The failed upload is not retried.


def test_missing_file_fails(explainer_service: ExplainerService, session_factory: sessionmaker) -> None:
    upload = add_upload(session_factory, with_file=False)

    run_once(explainer_service)

    stored = get_upload(session_factory, upload.uid)
    assert stored.status == UploadStatus.FAILED
    assert "not found" in stored.error_message


def test_fails_when_every_slide_fails(explainer_service: ExplainerService, session_factory: sessionmaker,
                                      fake_gemini: SimpleNamespace) -> None:
    fake_gemini.aio.models.failures["Slide"] = RuntimeError("API key not valid")
    upload = add_upload(session_factory)

    run_once(explainer_service)

    stored = get_upload(session_factory, upload.uid)
    assert stored.status == UploadStatus.FAILED
    assert "API key not valid" in stored.error_message


def test_done_when_only_some_slides_fail(explainer_service: ExplainerService, session_factory: sessionmaker,
                                         fake_gemini: SimpleNamespace) -> None:
    fake_gemini.aio.models.failures["Big-O"] = RuntimeError("boom")
    upload = add_upload(session_factory)

    run_once(explainer_service)

    stored = get_upload(session_factory, upload.uid)
    assert stored.status == UploadStatus.DONE
    errors = [slide["error"] for slide in stored.load_explanation()]
    assert sum(error is not None for error in errors) == 1


def test_recovers_uploads_interrupted_during_processing(
    explainer_service: ExplainerService, session_factory: sessionmaker
) -> None:
    upload = add_upload(session_factory)
    set_status(session_factory, upload.uid, UploadStatus.PROCESSING)

    assert explainer_service.recover_interrupted_uploads() == 1
    assert get_upload(session_factory, upload.uid).status == UploadStatus.PENDING


def test_writes_log_file(
    explainer_service: ExplainerService, session_factory: sessionmaker, system_dirs: SystemDirs,
    restore_logging: None,
) -> None:
    handlers = configure_logging(system_dirs.logs)
    upload = add_upload(session_factory)

    run_once(explainer_service)
    for handler in handlers:
        handler.flush()

    log_text = (system_dirs.logs / "explainer" / "explainer.log").read_text(encoding="utf-8")
    assert f"Processing upload uid={upload.uid.hex}" in log_text
    assert f"Finished upload uid={upload.uid.hex}" in log_text
