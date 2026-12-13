"""Logging for the Web API: to the console and to a daily rotating log file.

Flask's request log (the ``werkzeug`` logger) and the app's own messages both
propagate to the root logger, so they all end up in the same file.
"""

import logging
import re
from logging.handlers import TimedRotatingFileHandler
from pathlib import Path

LOG_FORMAT = "%(asctime)s %(levelname)-8s [%(name)s] %(message)s"
LOG_FILE_NAME = "web_api.log"
DAYS_TO_KEEP = 5
_ANSI_COLOR_CODES = re.compile(r"\x1b\[[0-9;]*m")


class PlainTextFormatter(logging.Formatter):
    """Strips the terminal color codes werkzeug adds, so log files stay easy to read and search."""

    def format(self, record: logging.LogRecord) -> str:
        return _ANSI_COLOR_CODES.sub("", super().format(record))


def configure_logging(logs_root: Path, verbose: bool = False) -> list[logging.Handler]:
    """Send logs to the console and to ``<logs_root>/web_api/web_api.log``.

    A new log file is started every midnight and the last ``DAYS_TO_KEEP`` days are kept.

    Returns:
        The handlers that were added to the root logger.
    """
    log_dir = logs_root / "web_api"
    log_dir.mkdir(parents=True, exist_ok=True)

    file_handler = TimedRotatingFileHandler(
        log_dir / LOG_FILE_NAME, when="midnight", backupCount=DAYS_TO_KEEP, encoding="utf-8"
    )
    file_handler.setFormatter(PlainTextFormatter(LOG_FORMAT))
    console_handler = logging.StreamHandler()
    console_handler.setFormatter(logging.Formatter(LOG_FORMAT))
    handlers: list[logging.Handler] = [file_handler, console_handler]

    root = logging.getLogger()
    root.setLevel(logging.DEBUG if verbose else logging.INFO)
    for handler in handlers:
        root.addHandler(handler)
    return handlers
