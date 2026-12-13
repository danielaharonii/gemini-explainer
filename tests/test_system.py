"""System tests: an end-to-end run-through of the whole system.

1. Start the Web API.
2. Start the Explainer.
3. Upload the demo presentation with the Python client (with an email).
4. Check its status with the Python client, until the explanation is ready -
   by UID, by filename + email, and in the user's history.

``test_end_to_end_with_real_processes`` starts the Web API and the Explainer as
two separate processes (exactly as a user would) and uses the real Gemini API.
It needs GEMINI_API_KEY and is skipped without it.

``test_end_to_end_with_fake_gemini`` runs the same flow offline: both components
run in background threads and Gemini is replaced by a fake.
"""

import os
import subprocess
import sys
import time
from pathlib import Path
from typing import Iterator

import pytest

from db import create_db_engine, create_tables
from explainer.service import ExplainerService
from explainer_client import ExplainerClient, ExplainerClientError
from tests.conftest import DEMO_PPTX, DEMO_TEXT_SLIDES, PROJECT_ROOT, SystemDirs, free_port

STARTUP_TIMEOUT = 15
PROCESSING_TIMEOUT = 180
EMAIL = "gemini.explainer.test@gmail.com"


def _assert_explained(status, expected_filename: str) -> None:
    assert status.is_done()
    assert status.filename == expected_filename
    assert len(status.explanation) == DEMO_TEXT_SLIDES
    assert all(slide["explanation"] for slide in status.explanation)


def _run_through(client: ExplainerClient, processing_timeout: float, poll_interval: float) -> None:
    """Upload the demo presentation and follow it until it is explained."""
    uid = client.upload(DEMO_PPTX, email=EMAIL)

    status = client.status(uid)
    assert status.status in {"pending", "processing", "done"}

    final_status = client.wait_until_done(uid, timeout=processing_timeout, poll_interval=poll_interval)
    _assert_explained(final_status, DEMO_PPTX.name)
    assert final_status.finish_time >= final_status.timestamp

    by_filename = client.status_by_filename(DEMO_PPTX.name, EMAIL)
    assert by_filename.uid == uid and by_filename.is_done()

    [summary] = client.history(EMAIL)
    assert summary.uid == uid and summary.is_done()


def test_end_to_end_with_fake_gemini(client: ExplainerClient, running_explainer: ExplainerService) -> None:
    _run_through(client, processing_timeout=10, poll_interval=0.1)


# --- Real processes -----------------------------------------------------------------------------

def _start(module: str, *args: str, env: dict[str, str], cwd: Path) -> subprocess.Popen:
    """Start ``python -m <module>`` as a separate process (its logs go to the log files)."""
    return subprocess.Popen(
        [sys.executable, "-m", module, *args],
        cwd=cwd, env=env, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
    )


def _wait_until_up(client: ExplainerClient, process: subprocess.Popen) -> None:
    deadline = time.monotonic() + STARTUP_TIMEOUT
    while time.monotonic() < deadline:
        assert process.poll() is None, "The Web API process exited unexpectedly"
        try:
            client.status("0" * 32)
        except ExplainerClientError as error:
            if error.status_code == 404:  # The server answered: it's up.
                return
        time.sleep(0.2)
    raise TimeoutError("The Web API did not start in time")


@pytest.fixture
def system_processes(system_dirs: SystemDirs, tmp_path: Path) -> Iterator[ExplainerClient]:
    """Start the Web API and the Explainer as two separate processes; yield a client for them.

    The processes run from a different working directory than the project, to make
    sure both still use the same shared folders.
    """
    engine = create_db_engine(system_dirs.db)  # Create the tables first, like `python -m db.init_db`.
    create_tables(engine)
    engine.dispose()
    port = free_port()
    env = {
        **os.environ,
        "PYTHONPATH": os.pathsep.join(filter(None, [str(PROJECT_ROOT), os.environ.get("PYTHONPATH")])),
        "GEMINI_EXPLAINER_DB_PATH": str(system_dirs.db),
        "GEMINI_EXPLAINER_UPLOADS_DIR": str(system_dirs.uploads),
        "GEMINI_EXPLAINER_OUTPUTS_DIR": str(system_dirs.outputs),
        "GEMINI_EXPLAINER_LOGS_DIR": str(system_dirs.logs),
    }
    web_api = _start("web_api", "--port", str(port), env=env, cwd=tmp_path)
    explainer = _start("explainer.service", "--interval", "1", env=env, cwd=tmp_path)
    client = ExplainerClient(f"http://127.0.0.1:{port}", timeout=10)
    try:
        _wait_until_up(client, web_api)
        yield client
    finally:
        client.close()
        for process in (web_api, explainer):
            process.terminate()
            process.wait(timeout=10)


@pytest.mark.skipif(not os.environ.get("GEMINI_API_KEY"), reason="GEMINI_API_KEY is not set")
def test_end_to_end_with_real_processes(system_processes: ExplainerClient, system_dirs: SystemDirs) -> None:
    _run_through(system_processes, processing_timeout=PROCESSING_TIMEOUT, poll_interval=1)

    # Each component wrote to its own log folder.
    assert (system_dirs.logs / "web_api" / "web_api.log").is_file()
    assert (system_dirs.logs / "explainer" / "explainer.log").is_file()
