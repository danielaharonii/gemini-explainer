"""Exceptions raised by the client."""


class ExplainerClientError(Exception):
    """A request to the Web API failed.

    Attributes:
        status_code: The HTTP status code, or None if the server could not be reached.
    """

    def __init__(self, message: str, status_code: int | None = None) -> None:
        super().__init__(message)
        self.status_code = status_code


class UploadNotFoundError(ExplainerClientError):
    """No upload matches the request (unknown UID, or no such filename for that email)."""


class UserNotFoundError(ExplainerClientError):
    """No user with the requested email has uploaded anything."""


class UploadFailedError(ExplainerClientError):
    """The Explainer could not process the upload. The message holds the error from the server."""
