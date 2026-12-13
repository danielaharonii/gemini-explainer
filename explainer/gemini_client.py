"""Asynchronous wrapper around the Gemini API.

Adds the things a raw API call does not give us out of the box:
a per-request timeout, a cap on concurrent requests, and retries with
exponential backoff for rate limiting (HTTP 429) and transient server errors.
"""

import asyncio
import logging
import os
from typing import Any

from explainer.prompts import SYSTEM_INSTRUCTION

logger = logging.getLogger(__name__)

API_KEY_ENV_VAR = "GEMINI_API_KEY"
MODEL_ENV_VAR = "GEMINI_MODEL"
DEFAULT_MODEL = "gemini-3.5-flash-lite"

RATE_LIMIT_STATUS = 429
RETRYABLE_STATUS_CODES = frozenset({RATE_LIMIT_STATUS, 500, 503, 504})


class ExplanationError(Exception):
    """Raised when Gemini could not produce an explanation for a prompt."""


def get_api_key() -> str:
    """Read the Gemini API key from the environment.

    Raises:
        ExplanationError: If the environment variable is missing or empty.
    """
    api_key = os.environ.get(API_KEY_ENV_VAR, "").strip()
    if not api_key:
        raise ExplanationError(
            f"The {API_KEY_ENV_VAR} environment variable is not set. "
            f'Run: export {API_KEY_ENV_VAR}="your-api-key"'
        )
    return api_key


def load_env_file() -> None:
    """Load variables (e.g. GEMINI_API_KEY) from a local .env file, if python-dotenv is installed."""
    try:
        from dotenv import load_dotenv
    except ImportError:
        return
    load_dotenv()


def create_client(api_key: str) -> Any:
    """Create a Gemini API client using the official google-genai SDK."""
    from google import genai  # Imported lazily so offline tests don't need the SDK.

    return genai.Client(api_key=api_key)


def _status_code(error: Exception) -> int | None:
    """Return the HTTP status code carried by a google-genai API error, if any."""
    code = getattr(error, "code", None)
    return code if isinstance(code, int) else None


def _is_retryable(error: Exception) -> bool:
    """Whether a failed request is worth retrying (timeouts, throttling, server errors)."""
    return isinstance(error, TimeoutError) or _status_code(error) in RETRYABLE_STATUS_CODES


class GeminiExplainer:
    """Sends prompts to Gemini concurrently, politely and with retries.

    Args:
        client: A google-genai ``Client`` (or any object exposing
            ``client.aio.models.generate_content``).
        model: Name of the Gemini model to use.
        timeout: Seconds to wait for a single request before giving up on it.
        max_concurrency: Maximum number of requests in flight at once. Keeps us
            under the free tier's requests-per-minute limit.
        max_retries: How many times to retry a timed-out, throttled or failed request.
        retry_base_delay: Initial backoff delay in seconds; doubles on each retry.
    """

    def __init__(
        self,
        client: Any,
        model: str = DEFAULT_MODEL,
        timeout: float = 60.0,
        max_concurrency: int = 5,
        max_retries: int = 3,
        retry_base_delay: float = 2.0,
    ) -> None:
        self._client = client
        self._model = model
        self._timeout = timeout
        self._semaphore = asyncio.Semaphore(max_concurrency)
        self._max_retries = max_retries
        self._retry_base_delay = retry_base_delay

    async def explain(self, prompt: str) -> str:
        """Send a prompt to Gemini and return the text of its reply.

        Raises:
            ExplanationError: If every attempt failed or the reply was empty.
        """
        async with self._semaphore:
            for attempt in range(self._max_retries + 1):
                try:
                    return await self._request(prompt)
                except ExplanationError:
                    raise
                except Exception as error:  # SDK raises several error types; classify below.
                    if not _is_retryable(error) or attempt == self._max_retries:
                        raise ExplanationError(_describe(error)) from error
                    delay = self._retry_base_delay * 2**attempt
                    logger.warning(
                        "%s - retrying in %.1fs (attempt %d/%d)",
                        _describe(error), delay, attempt + 1, self._max_retries,
                    )
                    await asyncio.sleep(delay)
        raise ExplanationError("Unreachable: retry loop exited without a result")

    async def _request(self, prompt: str) -> str:
        """Perform a single API call, bounded by the request timeout."""
        response = await asyncio.wait_for(
            self._client.aio.models.generate_content(
                model=self._model,
                contents=prompt,
                config={"system_instruction": SYSTEM_INSTRUCTION, "temperature": 0.4},
            ),
            timeout=self._timeout,
        )
        text = (getattr(response, "text", None) or "").strip()
        if not text:
            raise ExplanationError("Gemini returned an empty response (it may have been blocked)")
        return text


def _describe(error: Exception) -> str:
    """Human-readable one-line description of a failed request."""
    if isinstance(error, TimeoutError):
        return "Request timed out"
    if _status_code(error) == RATE_LIMIT_STATUS:
        return "Rate limit exceeded (HTTP 429)"
    return f"{type(error).__name__}: {error}"
