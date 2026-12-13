"""Locations shared by all parts of the system: the DB file and the data folders.

Every path is resolved from the location of this file, not from the current
working directory, so the Web API, the Explainer and the scripts always use the
same DB file and folders - no matter how or from where they are started.
Each location can be overridden with an environment variable (used by the tests).
"""

import os
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parent.parent
DB_FILE_NAME = "gemini_explainer.db"

DB_PATH_ENV_VAR = "GEMINI_EXPLAINER_DB_PATH"
UPLOADS_DIR_ENV_VAR = "GEMINI_EXPLAINER_UPLOADS_DIR"
OUTPUTS_DIR_ENV_VAR = "GEMINI_EXPLAINER_OUTPUTS_DIR"
LOGS_DIR_ENV_VAR = "GEMINI_EXPLAINER_LOGS_DIR"


def _path(env_var: str, default: Path) -> Path:
    """The path named by ``env_var``, or ``default`` if it isn't set."""
    override = os.environ.get(env_var, "").strip()
    return Path(override).resolve() if override else default


def db_path() -> Path:
    """The SQLite DB file, inside the dedicated ``db`` folder."""
    return _path(DB_PATH_ENV_VAR, PROJECT_ROOT / "db" / DB_FILE_NAME)


def uploads_dir() -> Path:
    """Folder where the Web API saves uploaded presentations."""
    return _path(UPLOADS_DIR_ENV_VAR, PROJECT_ROOT / "uploads")


def outputs_dir() -> Path:
    """Folder where the Explainer saves the explanation JSON files."""
    return _path(OUTPUTS_DIR_ENV_VAR, PROJECT_ROOT / "outputs")


def logs_dir() -> Path:
    """Root folder for log files (each component writes to its own sub-folder)."""
    return _path(LOGS_DIR_ENV_VAR, PROJECT_ROOT / "logs")
