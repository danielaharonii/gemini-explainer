"""Tests for the end-to-end pipeline with a fake Gemini client."""

import asyncio
import json
from pathlib import Path

from explainer.gemini_client import GeminiExplainer
from explainer.pipeline import default_output_path, explain_presentation
from tests.conftest import make_fake_client


def test_one_failing_slide_does_not_crash_the_run(demo_pptx: Path) -> None:
    client = make_fake_client(failures={"Big-O": RuntimeError("boom")})
    explainer = GeminiExplainer(client, max_retries=0)

    output_path = asyncio.run(explain_presentation(demo_pptx, explainer))

    entries = {entry["slide_number"]: entry for entry in json.loads(output_path.read_text())}
    assert entries[5]["explanation"] is None and entries[5]["error"]
    assert all(entries[n]["explanation"] for n in (1, 2, 3, 6))


def test_prompts_contain_slide_content(demo_pptx: Path) -> None:
    client = make_fake_client()
    asyncio.run(explain_presentation(demo_pptx, GeminiExplainer(client)))

    prompts = client.aio.models.prompts
    assert len(prompts) == 5
    recursion_prompt = next(p for p in prompts if "Slide Title: Introduction to Recursion" in p)
    assert "beginner software developer" in recursion_prompt
    assert "Base case and recursive case." in recursion_prompt


def test_output_path_has_same_base_name(tmp_path: Path) -> None:
    pptx = tmp_path / "lecture 1.pptx"
    assert default_output_path(pptx) == tmp_path / "lecture 1.json"
    assert default_output_path(pptx, tmp_path / "out") == tmp_path / "out" / "lecture 1.json"


def test_writes_to_custom_output_dir(demo_pptx: Path, tmp_path: Path) -> None:
    output_dir = tmp_path / "results"
    output_path = asyncio.run(explain_presentation(demo_pptx, GeminiExplainer(make_fake_client()), output_dir))
    assert output_path == output_dir / "demo_presentation.json"
    assert output_path.is_file()
