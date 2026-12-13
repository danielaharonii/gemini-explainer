"""Shared pytest fixtures."""

import logging
import shutil
from dataclasses import dataclass
from pathlib import Path
from types import SimpleNamespace
from typing import Iterator

import pytest


PROJECT_ROOT = Path(__file__).resolve().parent.parent
DEMO_PPTX = PROJECT_ROOT / "demo" / "demo_presentation.pptx"
DEMO_TEXT_SLIDES = 5  # The demo has 6 slides, one of which is empty and is skipped.


class FakeModels:
    """Stands in for ``client.aio.models``; records prompts and returns canned replies."""

    def __init__(self, failures: dict[str, Exception] | None = None) -> None:
        self.prompts: list[str] = []
        self._failures = failures or {}

    async def generate_content(self, model: str, contents: str, config: dict) -> SimpleNamespace:
        self.prompts.append(contents)
        for marker, error in self._failures.items():
            if marker in contents:
                raise error
        return SimpleNamespace(text=f"Explanation for: {contents.splitlines()[-1]}")


def make_fake_client(failures: dict[str, Exception] | None = None) -> SimpleNamespace:
    """A fake google-genai client exposing ``client.aio.models.generate_content``."""
    return SimpleNamespace(aio=SimpleNamespace(models=FakeModels(failures)))


@dataclass(frozen=True)
class SystemDirs:
    """The folders shared by the components, isolated per test."""

    uploads: Path
    outputs: Path
    logs: Path


@pytest.fixture
def demo_pptx(tmp_path: Path) -> Path:
    """A fresh copy of the demo presentation in a temporary folder."""
    copy = tmp_path / DEMO_PPTX.name
    shutil.copy(DEMO_PPTX, copy)
    return copy


@pytest.fixture
def system_dirs(tmp_path: Path) -> SystemDirs:
    """Empty uploads / outputs / logs folders for one test."""
    dirs = SystemDirs(uploads=tmp_path / "uploads", outputs=tmp_path / "outputs", logs=tmp_path / "logs")
    for folder in (dirs.uploads, dirs.outputs, dirs.logs):
        folder.mkdir()
    return dirs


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
