"""Email validation for uploads.

An email is accepted only if:
- its format is valid,
- its domain really exists and accepts email (a DNS check, optional), and
- it is not from a temporary / disposable email service.
"""

from disposable_email_domains import blocklist as DISPOSABLE_DOMAINS
from email_validator import EmailNotValidError, validate_email as check_email


class InvalidEmailError(ValueError):
    """Raised when an email address is not acceptable. The message says why."""


def normalize_email(email: str) -> str:
    """The form emails are stored in: no surrounding spaces, lowercase."""
    return email.strip().lower()


def validate_email(email: str, check_deliverability: bool = True) -> str:
    """Validate an email address and return it in normalized form.

    Args:
        email: The address to check.
        check_deliverability: Also check (with DNS) that the domain can receive email.

    Raises:
        InvalidEmailError: If the address is invalid, can't receive email, or is disposable.
    """
    try:
        result = check_email(email.strip(), check_deliverability=check_deliverability)
    except EmailNotValidError as error:
        raise InvalidEmailError(str(error)) from error

    normalized = normalize_email(result.normalized)
    domain = normalized.rsplit("@", 1)[1]
    if domain in DISPOSABLE_DOMAINS:
        raise InvalidEmailError(f"Disposable email addresses are not allowed ({domain}).")
    return normalized
