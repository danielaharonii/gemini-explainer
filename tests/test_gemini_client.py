"""Unit tests for the Gemini wrapper: timeout, retries on 429, concurrency and error handling."""

import asyncio
from types import SimpleNamespace

import pytest

from explainer.gemini_client import ExplanationError, GeminiExplainer, get_api_key


class ApiError(Exception):
    """Mimics google.genai.errors.APIError, which carries an HTTP status ``code``."""

    def __init__(self, code: int) -> None:
        super().__init__(f"HTTP {code}")
        self.code = code


class ScriptedModels:
    """Fake ``client.aio.models`` that plays back a list of outcomes, one per call."""

    def __init__(self, outcomes: list, delay: float = 0.0) -> None:
        self._outcomes = list(outcomes)
        self._delay = delay
        self.calls = 0
        self.in_flight = 0
        self.max_in_flight = 0

    async def generate_content(self, **kwargs) -> SimpleNamespace:
        self.calls += 1
        self.in_flight += 1
        self.max_in_flight = max(self.max_in_flight, self.in_flight)
        try:
            await asyncio.sleep(self._delay)
            outcome = self._outcomes.pop(0) if self._outcomes else "ok"
            if isinstance(outcome, Exception):
                raise outcome
            return SimpleNamespace(text=outcome)
        finally:
            self.in_flight -= 1


def make_explainer(models: ScriptedModels, **kwargs) -> GeminiExplainer:
    defaults = {"timeout": 1.0, "max_retries": 2, "retry_base_delay": 0.0}
    client = SimpleNamespace(aio=SimpleNamespace(models=models))
    return GeminiExplainer(client=client, **{**defaults, **kwargs})


def test_returns_response_text() -> None:
    explainer = make_explainer(ScriptedModels(["  An explanation.  "]))
    assert asyncio.run(explainer.explain("prompt")) == "An explanation."


def test_retries_after_rate_limit() -> None:
    models = ScriptedModels([ApiError(429), ApiError(429), "Finally"])
    assert asyncio.run(make_explainer(models).explain("prompt")) == "Finally"
    assert models.calls == 3


def test_gives_up_after_max_retries() -> None:
    models = ScriptedModels([ApiError(429)] * 10)
    with pytest.raises(ExplanationError, match="429"):
        asyncio.run(make_explainer(models, max_retries=2).explain("prompt"))
    assert models.calls == 3


def test_does_not_retry_client_errors() -> None:
    models = ScriptedModels([ApiError(400)])
    with pytest.raises(ExplanationError):
        asyncio.run(make_explainer(models).explain("prompt"))
    assert models.calls == 1


def test_request_timeout() -> None:
    models = ScriptedModels(["too slow"], delay=0.5)
    with pytest.raises(ExplanationError, match="timed out"):
        asyncio.run(make_explainer(models, timeout=0.05, max_retries=0).explain("prompt"))


def test_empty_response_is_an_error() -> None:
    with pytest.raises(ExplanationError, match="empty"):
        asyncio.run(make_explainer(ScriptedModels([""])).explain("prompt"))


def test_limits_concurrent_requests() -> None:
    models = ScriptedModels([], delay=0.02)
    explainer = make_explainer(models, max_concurrency=2)

    async def run_many() -> None:
        await asyncio.gather(*(explainer.explain(f"prompt {i}") for i in range(6)))

    asyncio.run(run_many())
    assert models.calls == 6
    assert models.max_in_flight == 2


def test_missing_api_key(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("GEMINI_API_KEY", raising=False)
    with pytest.raises(ExplanationError, match="GEMINI_API_KEY"):
        get_api_key()
