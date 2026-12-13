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
    """No upload exists with the requested UID."""
