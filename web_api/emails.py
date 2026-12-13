"""Email helpers for uploads."""


def normalize_email(email: str) -> str:
    """The form emails are stored in: no surrounding spaces, lowercase."""
    return email.strip().lower()
