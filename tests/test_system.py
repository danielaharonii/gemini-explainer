"""System tests: run the explainer end to end on the demo presentation.

``test_script_creates_json_with_real_gemini`` runs the actual script as a
separate process and calls the real Gemini API. It needs GEMINI_API_KEY and
is skipped without it.

``test_cli_creates_json_with_fake_gemini`` runs the same CLI flow in-process
with Gemini replaced by a fake, so the full pipeline is verified offline too.
"""

import json
import os
import subprocess
import sys
from pathlib import Path

import pytest

from explainer import cli
from tests.conftest import PROJECT_ROOT, make_fake_client

DEMO_TEXT_SLIDES = 5  # The demo has 6 slides, one of which is empty and must be skipped.


def _assert_valid_output(json_path: Path) -> list[dict]:
    assert json_path.is_file(), f"Expected output file {json_path}"
    explanations = json.loads(json_path.read_text(encoding="utf-8"))
    assert isinstance(explanations, list)
    assert len(explanations) == DEMO_TEXT_SLIDES
    return explanations


@pytest.mark.skipif(not os.environ.get("GEMINI_API_KEY"), reason="GEMINI_API_KEY is not set")
def test_script_creates_json_with_real_gemini(demo_pptx: Path) -> None:
    result = subprocess.run(
        [sys.executable, "-m", "explainer", demo_pptx.name],
        cwd=demo_pptx.parent,  # Run from the presentation's folder, using a relative path.
        env={**os.environ, "PYTHONPATH": str(PROJECT_ROOT)},
        capture_output=True,
        text=True,
        timeout=300,
    )

    assert result.returncode == 0, result.stderr
    explanations = _assert_valid_output(demo_pptx.with_suffix(".json"))
    assert any(entry["explanation"] for entry in explanations), "No slide was explained"


def test_cli_creates_json_with_fake_gemini(
    demo_pptx: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture
) -> None:
    monkeypatch.setenv("GEMINI_API_KEY", "fake-key")
    monkeypatch.setattr(cli, "create_client", lambda api_key: make_fake_client())
    monkeypatch.chdir(demo_pptx.parent)

    exit_code = cli.main([demo_pptx.name])

    assert exit_code == 0
    expected_output = Path("demo_presentation.json")
    assert capsys.readouterr().out.strip() == str(expected_output)
    explanations = _assert_valid_output(expected_output)
    assert all(entry["explanation"] and entry["error"] is None for entry in explanations)
    assert [entry["slide_number"] for entry in explanations] == [1, 2, 3, 5, 6]


def test_cli_fails_cleanly_without_api_key(demo_pptx: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("GEMINI_API_KEY", raising=False)
    monkeypatch.setattr(cli.config, "load_env_file", lambda: None)

    assert cli.main([str(demo_pptx)]) == 1
    assert not demo_pptx.with_suffix(".json").exists()


def test_cli_fails_cleanly_for_missing_file(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("GEMINI_API_KEY", "fake-key")
    monkeypatch.setattr(cli, "create_client", lambda api_key: make_fake_client())

    assert cli.main([str(tmp_path / "missing.pptx")]) == 1
