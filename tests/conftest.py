"""Shared pytest fixtures."""

import shutil
from pathlib import Path
from types import SimpleNamespace

import pytest

PROJECT_ROOT = Path(__file__).resolve().parent.parent
DEMO_PPTX = PROJECT_ROOT / "demo" / "demo_presentation.pptx"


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


@pytest.fixture
def demo_pptx(tmp_path: Path) -> Path:
    """A fresh copy of the demo presentation in a temporary folder."""
    copy = tmp_path / DEMO_PPTX.name
    shutil.copy(DEMO_PPTX, copy)
    return copy
