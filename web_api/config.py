"""Locations of the folders the Web API shares with the Explainer.

The defaults are resolved from this file's location (not the current working
directory), so the Web API and the Explainer always agree on the same folders
no matter where they are started from. Each folder can be overridden with an
environment variable - the Explainer reads the same variables.
"""

import os
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parent.parent

UPLOADS_DIR_ENV_VAR = "GEMINI_EXPLAINER_UPLOADS_DIR"
OUTPUTS_DIR_ENV_VAR = "GEMINI_EXPLAINER_OUTPUTS_DIR"
LOGS_DIR_ENV_VAR = "GEMINI_EXPLAINER_LOGS_DIR"


def _folder(env_var: str, default_name: str) -> Path:
    """The folder named by ``env_var``, or ``<project root>/<default_name>``."""
    override = os.environ.get(env_var, "").strip()
    return Path(override).resolve() if override else PROJECT_ROOT / default_name


def uploads_dir() -> Path:
    """Folder where the Web API drops uploaded presentations."""
    return _folder(UPLOADS_DIR_ENV_VAR, "uploads")


def outputs_dir() -> Path:
    """Folder where the Explainer writes the explanation JSON files."""
    return _folder(OUTPUTS_DIR_ENV_VAR, "outputs")


def logs_dir() -> Path:
    """Root folder for log files. The Web API writes to its own ``web_api`` sub-folder."""
    return _folder(LOGS_DIR_ENV_VAR, "logs")

