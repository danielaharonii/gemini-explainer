"""Shared pytest fixtures.

Every test gets its own temporary DB file and uploads / outputs / logs folders.
Fixtures for the system run each component in the background:
- ``web_api_url`` serves the Flask app on a free port in a background thread.
- ``running_explainer`` runs the Explainer service loop in a background thread,
  with Gemini replaced by a fake so the tests run offline.
"""

import asyncio
import logging
import shutil
import socket
import threading
import uuid
from dataclasses import dataclass
from pathlib import Path
from types import SimpleNamespace
from typing import Iterator

import pytest
from sqlalchemy import select
from sqlalchemy.orm import sessionmaker
from werkzeug.serving import make_server

from db import Upload, UploadStatus, User, config, create_db_engine, create_session_factory, create_tables
from explainer.gemini_client import GeminiExplainer
from explainer.service import ExplainerService
from explainer_client import ExplainerClient
from web_api.app import create_app

PROJECT_ROOT = Path(__file__).resolve().parent.parent
DEMO_PPTX = PROJECT_ROOT / "demo" / "demo_presentation.pptx"
DEMO_TEXT_SLIDES = 5  # The demo has 6 slides, one of which is empty and is skipped.


class FakeModels:
    """Stands in for ``client.aio.models``; records prompts and returns canned replies."""

    def __init__(self, failures: dict[str, Exception] | None = None) -> None:
        self.prompts: list[str] = []
        self.failures = failures or {}

    async def generate_content(self, model: str, contents: str, config: dict) -> SimpleNamespace:
        self.prompts.append(contents)
        for marker, error in self.failures.items():
            if marker in contents:
                raise error
        return SimpleNamespace(text=f"Explanation for: {contents.splitlines()[-1]}")


def make_fake_client(failures: dict[str, Exception] | None = None) -> SimpleNamespace:
    """A fake google-genai client exposing ``client.aio.models.generate_content``."""
    return SimpleNamespace(aio=SimpleNamespace(models=FakeModels(failures)))


def free_port() -> int:
    """A TCP port that is currently free on localhost."""
    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        return sock.getsockname()[1]


@dataclass(frozen=True)
class SystemDirs:
    """The DB file and folders shared by the components, isolated per test."""

    db: Path
    uploads: Path
    outputs: Path
    logs: Path


def add_upload(
    session_factory: sessionmaker,
    filename: str = "lecture.pptx",
    email: str | None = None,
    with_file: bool = True,
) -> Upload:
    """Create a pending upload directly in the DB (and its file), the way the Web API does."""
    with session_factory() as session:
        user = None
        if email:
            user = session.scalar(select(User).where(User.email == email)) or User(email=email)
        upload = Upload(uid=uuid.uuid4(), filename=filename, user=user)
        session.add(upload)
        session.commit()
    if with_file:
        upload.upload_path.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy(DEMO_PPTX, upload.upload_path)
    return upload


def get_upload(session_factory: sessionmaker, uid: uuid.UUID | str) -> Upload | None:
    """Read an upload fresh from the DB."""
    uid = uid if isinstance(uid, uuid.UUID) else uuid.UUID(uid)
    with session_factory() as session:
        return session.scalar(select(Upload).where(Upload.uid == uid))


def set_status(session_factory: sessionmaker, uid: uuid.UUID, status: UploadStatus, error: str | None = None) -> None:
    """Move an upload to a finished status, as the Explainer would."""
    with session_factory() as session:
        upload = session.scalars(select(Upload).where(Upload.uid == uid)).one()
        if status == UploadStatus.DONE:
            upload.mark_done()
        elif status == UploadStatus.FAILED:
            upload.mark_failed(error or "Something went wrong")
        else:
            upload.status = status
        session.commit()


@pytest.fixture
def demo_pptx(tmp_path: Path) -> Path:
    """A fresh copy of the demo presentation in a temporary folder."""
    copy = tmp_path / DEMO_PPTX.name
    shutil.copy(DEMO_PPTX, copy)
    return copy


@pytest.fixture
def system_dirs(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> SystemDirs:
    """A fresh DB path and empty uploads / outputs / logs folders, used by all the code in this test."""
    dirs = SystemDirs(
        db=tmp_path / "db" / "test.db",
        uploads=tmp_path / "uploads",
        outputs=tmp_path / "outputs",
        logs=tmp_path / "logs",
    )
    for folder in (dirs.uploads, dirs.outputs, dirs.logs):
        folder.mkdir()
    monkeypatch.setenv(config.DB_PATH_ENV_VAR, str(dirs.db))
    monkeypatch.setenv(config.UPLOADS_DIR_ENV_VAR, str(dirs.uploads))
    monkeypatch.setenv(config.OUTPUTS_DIR_ENV_VAR, str(dirs.outputs))
    monkeypatch.setenv(config.LOGS_DIR_ENV_VAR, str(dirs.logs))
    return dirs


@pytest.fixture
def session_factory(system_dirs: SystemDirs) -> Iterator[sessionmaker]:
    """Sessions for a new, empty test DB with all the tables."""
    engine = create_db_engine(system_dirs.db)
    create_tables(engine)
    yield create_session_factory(engine)
    engine.dispose()  # Release the DB file (needed on Windows to delete it).


@pytest.fixture
def restore_logging() -> Iterator[None]:
    """Undo any handlers/levels a test adds to the root logger."""
    root = logging.getLogger()
    handlers, level = list(root.handlers), root.level
    yield
    for handler in root.handlers[:]:
        if handler not in handlers:
            root.removeHandler(handler)
            handler.close()
    root.setLevel(level)


@pytest.fixture
def web_api_url(session_factory: sessionmaker) -> Iterator[str]:
    """Run the Web API on a free port in a background thread; yields its base URL."""
    app = create_app(session_factory, check_email_deliverability=False)
    server = make_server("127.0.0.1", 0, app, threaded=True)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    yield f"http://127.0.0.1:{server.server_port}"
    server.shutdown()
    thread.join(timeout=5)


@pytest.fixture
def client(web_api_url: str) -> Iterator[ExplainerClient]:
    """A Python client connected to the test Web API."""
    with ExplainerClient(web_api_url, timeout=10) as api_client:
        yield api_client


@pytest.fixture
def fake_gemini() -> SimpleNamespace:
    """A fake Gemini client whose ``aio.models.prompts`` records every request."""
    return make_fake_client()


@pytest.fixture
def explainer_service(session_factory: sessionmaker, fake_gemini: SimpleNamespace) -> ExplainerService:
    """An Explainer service wired to the test DB and a fake Gemini (not started)."""
    explainer = GeminiExplainer(fake_gemini, max_retries=0)
    return ExplainerService(explainer, session_factory, poll_interval=0.1)


@pytest.fixture
def running_explainer(explainer_service: ExplainerService) -> Iterator[ExplainerService]:
    """Run the Explainer service loop in a background thread for the duration of a test."""
    thread = threading.Thread(target=asyncio.run, args=(explainer_service.run_forever(),), daemon=True)
    thread.start()
    yield explainer_service
    explainer_service.stop()
    thread.join(timeout=5)
