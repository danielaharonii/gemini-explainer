"""Python client for the Gemini Explainer Web API."""

from explainer_client.client import DEFAULT_BASE_URL, ExplainerClient
from explainer_client.errors import (
    ExplainerClientError,
    UploadFailedError,
    UploadNotFoundError,
    UserNotFoundError,
)
from explainer_client.status import Status

__all__ = [
    "DEFAULT_BASE_URL",
    "ExplainerClient",
    "ExplainerClientError",
    "Status",
    "UploadFailedError",
    "UploadNotFoundError",
    "UserNotFoundError",
]
__version__ = "1.1.0"
