"""HTTP client for the Gemini Explainer Web API."""

import time
from pathlib import Path
from typing import Any
from urllib.parse import quote

import requests

from explainer_client.errors import (
    ExplainerClientError,
    UploadFailedError,
    UploadNotFoundError,
    UserNotFoundError,
)
from explainer_client.status import Status

DEFAULT_BASE_URL = "http://127.0.0.1:5000"


class ExplainerClient:
    """Talks to the Web API: uploads presentations and checks their status.

    Args:
        base_url: Address of the Web API, e.g. ``"http://127.0.0.1:5000"``.
        timeout: Seconds to wait for each HTTP request.

    Can be used as a context manager, which closes the HTTP session on exit::

        with ExplainerClient() as client:
            uid = client.upload("lecture.pptx", email="me@example.com")
    """

    def __init__(self, base_url: str = DEFAULT_BASE_URL, timeout: float = 30.0) -> None:
        self.base_url = base_url.rstrip("/")
        self.timeout = timeout
        self._session = requests.Session()

    def upload(self, file_path: str | Path, email: str | None = None) -> str:
        """Upload a presentation for explanation.

        Args:
            file_path: Path of the .pptx file.
            email: Optional email to associate the upload with. Without it the upload is anonymous.

        Returns:
            The UID of the upload, used later to check its status.

        Raises:
            FileNotFoundError: If the file does not exist.
            ExplainerClientError: If the server rejected the upload (e.g. an invalid email)
                or could not be reached.
        """
        path = Path(file_path)
        if not path.is_file():
            raise FileNotFoundError(f"File not found: {path}")
        form = {"email": email} if email else None
        with path.open("rb") as file:
            data = self._request("POST", "/upload", files={"file": (path.name, file)}, data=form)
        return data["uid"]

    def status(self, uid: str) -> Status:
        """Get the status of an upload by its UID.

        Raises:
            UploadNotFoundError: If there is no upload with this UID.
            ExplainerClientError: For any other error, or if the server could not be reached.
        """
        return self._get_status(f"/status/{quote(uid, safe='')}", None, f"No upload found with UID '{uid}'")

    def status_by_filename(self, filename: str, email: str) -> Status:
        """Get the status of the latest upload with this filename, made with this email.

        Raises:
            UploadNotFoundError: If this email has no upload with this filename.
            ExplainerClientError: For any other error, or if the server could not be reached.
        """
        return self._get_status(
            "/status", {"filename": filename, "email": email}, f"No upload of '{filename}' found for {email}"
        )

    def history(self, email: str) -> list[Status]:
        """Summaries of all uploads made with this email, newest first (without explanations).

        Raises:
            UserNotFoundError: If nothing was ever uploaded with this email.
            ExplainerClientError: For an invalid email or any other error.
        """
        try:
            data = self._request("GET", "/history", params={"email": email})
        except ExplainerClientError as error:
            if error.status_code == 404:
                raise UserNotFoundError(f"No uploads found for {email}", 404) from error
            raise
        return [Status.from_dict(item) for item in data]

    def wait_until_done(self, uid: str, timeout: float = 300.0, poll_interval: float = 2.0) -> Status:
        """Poll the status of an upload until it is done.

        Raises:
            UploadFailedError: If the Explainer failed to process the upload.
            TimeoutError: If the upload is not finished within ``timeout`` seconds.
            UploadNotFoundError / ExplainerClientError: As in ``status``.
        """
        deadline = time.monotonic() + timeout
        while True:
            status = self.status(uid)
            if status.is_done():
                return status
            if status.is_failed():
                raise UploadFailedError(f"Processing of upload '{uid}' failed: {status.error}")
            if time.monotonic() >= deadline:
                raise TimeoutError(f"Upload '{uid}' was not processed within {timeout:.0f} seconds")
            time.sleep(poll_interval)

    def close(self) -> None:
        """Close the underlying HTTP session."""
        self._session.close()

    def __enter__(self) -> "ExplainerClient":
        return self

    def __exit__(self, *exc_info: object) -> None:
        self.close()

    def _get_status(self, path: str, params: dict[str, str] | None, not_found_message: str) -> Status:
        """GET a status endpoint and parse the result, turning 404 into UploadNotFoundError."""
        try:
            data = self._request("GET", path, params=params)
        except ExplainerClientError as error:
            if error.status_code == 404:
                raise UploadNotFoundError(not_found_message, 404) from error
            raise
        return Status.from_dict(data)

    def _request(self, method: str, path: str, **kwargs: Any) -> Any:
        """Send a request and return the JSON body, raising ExplainerClientError on failure."""
        url = f"{self.base_url}{path}"
        try:
            response = self._session.request(method, url, timeout=self.timeout, **kwargs)
        except requests.RequestException as error:
            raise ExplainerClientError(f"Could not reach the Web API at {self.base_url}: {error}") from error

        if not response.ok:
            raise ExplainerClientError(_error_message(response), response.status_code)
        try:
            return response.json()
        except ValueError as error:
            raise ExplainerClientError("The Web API returned an invalid response", response.status_code) from error


def _error_message(response: requests.Response) -> str:
    """Best-effort human-readable message from an error response."""
    try:
        message = response.json().get("error")
    except (ValueError, AttributeError):
        message = None
    return f"HTTP {response.status_code}: {message or response.reason}"
