"""Tests for the Explainer service that watches the uploads folder."""

import asyncio
import json
import logging
import shutil
from datetime import datetime, timezone
from pathlib import Path
from types import SimpleNamespace

from explainer.logging_setup import configure_logging
from explainer.service import ExplainerService, parse_upload
from tests.conftest import DEMO_PPTX, DEMO_TEXT_SLIDES, SystemDirs
from web_api.storage import UploadStore

UID = "0123456789abcdef0123456789abcdef"


def drop_upload(uploads: Path, original_name: str = "lecture.pptx", uid: str = UID) -> Path:
    """Put a file in the uploads folder the way the Web API names it."""
    path = uploads / f"20261213T094005Z_{uid}_{original_name}"
    shutil.copy(DEMO_PPTX, path)
    return path


def run_once(service: ExplainerService) -> int:
    return asyncio.run(service.run_once())


def test_processes_new_upload(explainer_service: ExplainerService, system_dirs: SystemDirs) -> None:
    upload = drop_upload(system_dirs.uploads)

    assert run_once(explainer_service) == 1

    output = system_dirs.outputs / f"{upload.stem}.json"
    explanations = json.loads(output.read_text(encoding="utf-8"))
    assert len(explanations) == DEMO_TEXT_SLIDES
    assert all(entry["explanation"] for entry in explanations)


def test_only_processes_new_files(
    explainer_service: ExplainerService, system_dirs: SystemDirs, fake_gemini: SimpleNamespace
) -> None:
    drop_upload(system_dirs.uploads)
    run_once(explainer_service)
    requests_after_first_run = len(fake_gemini.aio.models.prompts)

    assert run_once(explainer_service) == 0
    assert len(fake_gemini.aio.models.prompts) == requests_after_first_run

    drop_upload(system_dirs.uploads, uid="f" * 32)
    assert run_once(explainer_service) == 1


def test_skips_uploads_that_already_have_output(
    explainer_service: ExplainerService, system_dirs: SystemDirs, fake_gemini: SimpleNamespace
) -> None:
    upload = drop_upload(system_dirs.uploads)
    (system_dirs.outputs / f"{upload.stem}.json").write_text("[]", encoding="utf-8")

    assert run_once(explainer_service) == 0
    assert fake_gemini.aio.models.prompts == []


def test_ignores_temporary_and_non_pptx_files(explainer_service: ExplainerService, system_dirs: SystemDirs) -> None:
    (system_dirs.uploads / f".20261213T094005Z_{UID}_x.pptx.part").write_bytes(b"partial")
    (system_dirs.uploads / "readme.txt").write_text("not a presentation")

    assert explainer_service.find_new_uploads() == []


def test_broken_upload_is_logged_and_not_retried(
    explainer_service: ExplainerService, system_dirs: SystemDirs, caplog
) -> None:
    broken = system_dirs.uploads / f"20261213T094005Z_{UID}_broken.pptx"
    broken.write_bytes(b"this is not a real pptx")
    good = drop_upload(system_dirs.uploads, uid="f" * 32)

    with caplog.at_level(logging.ERROR):
        assert run_once(explainer_service) == 1
    assert "Failed to process upload" in caplog.text
    assert (system_dirs.outputs / f"{good.stem}.json").exists()
    assert explainer_service.find_new_uploads() == []  # The broken file is not retried.


def test_prompt_uses_original_presentation_name(
    explainer_service: ExplainerService, system_dirs: SystemDirs, fake_gemini: SimpleNamespace
) -> None:
    drop_upload(system_dirs.uploads, original_name="Recursion_lecture.pptx")
    run_once(explainer_service)

    assert all("Presentation: Recursion_lecture\n" in prompt for prompt in fake_gemini.aio.models.prompts)


def test_parse_upload() -> None:
    upload = parse_upload(Path(f"20261213T094005Z_{UID}_my_lecture.pptx"))

    assert upload.uid == UID
    assert upload.original_name == "my_lecture.pptx"
    assert upload.timestamp == datetime(2026, 12, 13, 9, 40, 5, tzinfo=timezone.utc)


def test_output_naming_matches_web_api(explainer_service: ExplainerService, system_dirs: SystemDirs) -> None:
    """The Web API must look for the output exactly where the Explainer writes it."""
    upload_path = drop_upload(system_dirs.uploads)
    upload = UploadStore(system_dirs.uploads, system_dirs.outputs).find(UID)

    assert upload is not None
    assert UploadStore(system_dirs.uploads, system_dirs.outputs).output_path(upload) == \
        explainer_service.output_path_for(upload_path)


def test_writes_log_file(
    explainer_service: ExplainerService, system_dirs: SystemDirs, restore_logging: None
) -> None:
    handlers = configure_logging(system_dirs.logs)
    drop_upload(system_dirs.uploads)

    run_once(explainer_service)
    for handler in handlers:
        handler.flush()

    log_text = (system_dirs.logs / "explainer" / "explainer.log").read_text(encoding="utf-8")
    assert f"Processing upload uid={UID}" in log_text
    assert f"Finished upload uid={UID}" in log_text
