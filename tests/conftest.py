"""Shared pytest fixtures."""

import shutil
from pathlib import Path

import pytest

PROJECT_ROOT = Path(__file__).resolve().parent.parent
DEMO_PPTX = PROJECT_ROOT / "demo" / "demo_presentation.pptx"


@pytest.fixture
def demo_pptx(tmp_path: Path) -> Path:
    """A fresh copy of the demo presentation in a temporary folder."""
    copy = tmp_path / DEMO_PPTX.name
    shutil.copy(DEMO_PPTX, copy)
    return copy
