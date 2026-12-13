"""Logging for the Explainer service: to the console and to a daily rotating log file."""

import logging
from logging.handlers import TimedRotatingFileHandler
from pathlib import Path

LOG_FORMAT = "%(asctime)s %(levelname)-8s [%(name)s] %(message)s"
LOG_FILE_NAME = "explainer.log"
DAYS_TO_KEEP = 5


def configure_logging(logs_root: Path, verbose: bool = False) -> list[logging.Handler]:
    """Send logs to the console and to ``<logs_root>/explainer/explainer.log``.

    A new log file is started every midnight and the last ``DAYS_TO_KEEP`` days are kept.

    Returns:
        The handlers that were added to the root logger.
    """
    log_dir = logs_root / "explainer"
    log_dir.mkdir(parents=True, exist_ok=True)

    formatter = logging.Formatter(LOG_FORMAT)
    file_handler = TimedRotatingFileHandler(
        log_dir / LOG_FILE_NAME, when="midnight", backupCount=DAYS_TO_KEEP, encoding="utf-8"
    )
    console_handler = logging.StreamHandler()
    handlers: list[logging.Handler] = [file_handler, console_handler]

    root = logging.getLogger()
    root.setLevel(logging.DEBUG if verbose else logging.INFO)
    for handler in handlers:
        handler.setFormatter(formatter)
        root.addHandler(handler)

    if not verbose:
        for noisy in ("httpx", "httpcore", "google_genai"):
            logging.getLogger(noisy).setLevel(logging.WARNING)
    return handlers
