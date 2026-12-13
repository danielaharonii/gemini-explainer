"""HTTP client for the Gemini Explainer Web API."""

import time
from pathlib import Path
from typing import Any
from urllib.parse import quote

import requests

from explainer_client.errors import ExplainerClientError, UploadNotFoundError
from explainer_client.status import Status

DEFAULT_BASE_URL = "http://127.0.0.1:5000"


class ExplainerClient:
    """Talks to the Web API: uploads presentations and checks their status.

    Args:
        base_url: Address of the Web API, e.g. ``"http://127.0.0.1:5000"``.
        timeout: Seconds to wait for each HTTP request.

    Can be used as a context manager, which closes the HTTP session on exit::

        with ExplainerClient() as client:
            uid = client.upload("lecture.pptx")
    """

    def __init__(self, base_url: str = DEFAULT_BASE_URL, timeout: float = 30.0) -> None:
        self.base_url = base_url.rstrip("/")
        self.timeout = timeout
        self._session = requests.Session()

    def upload(self, file_path: str | Path) -> str:
        """Upload a presentation for explanation.

        Args:
            file_path: Path of the .pptx file.

        Returns:
            The UID of the upload, used later to check its status.

        Raises:
            FileNotFoundError: If the file does not exist.
            ExplainerClientError: If the server rejected the upload or could not be reached.
        """
        path = Path(file_path)
        if not path.is_file():
            raise FileNotFoundError(f"File not found: {path}")
        with path.open("rb") as file:
            data = self._request("POST", "/upload", files={"file": (path.name, file)})
        return data["uid"]

    def status(self, uid: str) -> Status:
        """Get the processing status of an upload.

        Raises:
            UploadNotFoundError: If there is no upload with this UID.
            ExplainerClientError: For any other error response, or if the server could not be reached.
        """
        try:
            data = self._request("GET", f"/status/{quote(uid, safe='')}")
        except ExplainerClientError as error:
            if error.status_code == 404:
                raise UploadNotFoundError(f"No upload found with UID '{uid}'", 404) from error
            raise
        return Status.from_dict(data)

    def wait_until_done(self, uid: str, timeout: float = 300.0, poll_interval: float = 2.0) -> Status:
        """Poll the status of an upload until it is done.

        Raises:
            TimeoutError: If the upload is not done within ``timeout`` seconds.
            UploadNotFoundError / ExplainerClientError: As in ``status``.
        """
        deadline = time.monotonic() + timeout
        while True:
            status = self.status(uid)
            if status.is_done():
                return status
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

    def _request(self, method: str, path: str, **kwargs: Any) -> dict[str, Any]:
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
    except ValueError:
        message = None
    return f"HTTP {response.status_code}: {message or response.reason}"
