"""The Flask application: the HTTP endpoints of the Web API.

Endpoints:
    POST /upload             upload a .pptx file (form field ``file``) -> {"uid": ...}
    GET  /status/<uid>       status of an upload (also accepts GET /status?uid=<uid>)
    GET  /health             liveness check
"""

import logging
from pathlib import Path

from flask import Flask, Response, jsonify, request
from werkzeug.exceptions import HTTPException

from web_api import config
from web_api.storage import EmptyFileError, UploadStore

logger = logging.getLogger("web_api.app")

ALLOWED_EXTENSION = ".pptx"
MAX_UPLOAD_MB = 50

STATUS_DONE = "done"
STATUS_PENDING = "pending"
STATUS_NOT_FOUND = "not found"


def _error(message: str, status_code: int) -> tuple[Response, int]:
    """A JSON error response."""
    return jsonify(error=message), status_code


def create_app(uploads_dir: Path | None = None, outputs_dir: Path | None = None) -> Flask:
    """Create the Flask app.

    Args:
        uploads_dir: Folder for uploads. Defaults to the shared uploads folder.
        outputs_dir: Folder the Explainer writes outputs to. Defaults to the shared outputs folder.
    """
    app = Flask(__name__)
    app.config["MAX_CONTENT_LENGTH"] = MAX_UPLOAD_MB * 1024 * 1024
    app.json.ensure_ascii = False  # Keep non-English filenames and explanations readable.
    app.json.sort_keys = False
    store = UploadStore(uploads_dir or config.uploads_dir(), outputs_dir or config.outputs_dir())

    @app.post("/upload")
    def upload() -> tuple[Response, int]:
        """Save an uploaded presentation and return its UID."""
        file = request.files.get("file")
        if file is None or not file.filename:
            return _error("No file attached. Send the presentation in a form field named 'file'.", 400)
        if not file.filename.lower().endswith(ALLOWED_EXTENSION):
            return _error(f"Only {ALLOWED_EXTENSION} files are supported.", 400)

        try:
            saved = store.save(file)
        except EmptyFileError as error:
            return _error(str(error), 400)

        logger.info("Upload saved: uid=%s filename='%s' from %s", saved.uid, saved.filename, request.remote_addr)
        return jsonify(uid=saved.uid), 201

    @app.get("/status")
    @app.get("/status/<uid>")
    def status(uid: str | None = None) -> tuple[Response, int]:
        """Report whether an upload has been processed, and its explanation if it has."""
        uid = uid or request.args.get("uid", "")
        found = store.find(uid)
        if found is None:
            logger.info("Status requested for unknown uid=%s", uid)
            return jsonify(status=STATUS_NOT_FOUND, filename=None, timestamp=None, explanation=None), 404

        explanation = store.load_explanation(found)
        status_value = STATUS_DONE if explanation is not None else STATUS_PENDING
        logger.info("Status requested: uid=%s status=%s", found.uid, status_value)
        return jsonify(
            status=status_value,
            filename=found.filename,
            timestamp=found.timestamp.isoformat(),
            explanation=explanation,
        ), 200

    @app.get("/health")
    def health() -> tuple[Response, int]:
        """Lets clients and tests check that the server is up."""
        return jsonify(status="ok"), 200

    @app.errorhandler(HTTPException)
    def handle_http_error(error: HTTPException) -> tuple[Response, int]:
        """Return errors (404, 405, 413...) as JSON instead of HTML pages."""
        if error.code == 413:
            return _error(f"File too large. The maximum upload size is {MAX_UPLOAD_MB} MB.", 413)
        return _error(error.description or error.name, error.code or 500)

    return app
