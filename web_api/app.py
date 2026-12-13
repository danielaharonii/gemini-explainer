"""The Flask application: the HTTP endpoints of the Web API.

Endpoints:
    POST /upload                         upload a .pptx (form field ``file``, optional ``email``) -> {"uid": ...}
    GET  /status/<uid>                   status of an upload (also GET /status?uid=<uid>)
    GET  /status?filename=...&email=...  status of the latest upload with that filename by that user
    GET  /history?email=...              summary of all uploads of a user (also GET /history/<email>)
    GET  /health                         liveness check

All upload details are read from the DB; only the explanation itself is read
from the output file.
"""

import logging
import uuid
from typing import Any

from flask import Flask, Response, jsonify, request
from sqlalchemy import select
from sqlalchemy.orm import Session as DBSession
from sqlalchemy.orm import sessionmaker
from werkzeug.exceptions import HTTPException

from db import Session, Upload, User
from web_api.emails import InvalidEmailError, normalize_email, validate_email
from web_api.files import EmptyFileError, clean_filename, save_file

logger = logging.getLogger("web_api.app")

ALLOWED_EXTENSION = ".pptx"
MAX_UPLOAD_MB = 50
STATUS_NOT_FOUND = "not found"


def _error(message: str, status_code: int) -> tuple[Response, int]:
    """A JSON error response."""
    return jsonify(error=message), status_code


def upload_details(upload: Upload) -> dict[str, Any]:
    """The metadata of an upload, as returned by the status and history endpoints."""
    return {
        "uid": upload.uid.hex,
        "status": upload.status.value,
        "filename": upload.filename,
        "timestamp": upload.upload_time.isoformat(),
        "finish_time": upload.finish_time.isoformat() if upload.finish_time else None,
        "error": upload.error_message,
    }


def _not_found_details() -> dict[str, Any]:
    """The status response for an upload that doesn't exist."""
    return {
        "uid": None,
        "status": STATUS_NOT_FOUND,
        "filename": None,
        "timestamp": None,
        "finish_time": None,
        "error": None,
        "explanation": None,
    }


def get_or_create_user(session: DBSession, email: str) -> User:
    """The user with this (normalized) email, created if it doesn't exist yet."""
    user = session.scalar(select(User).where(User.email == email))
    if user is None:
        user = User(email=email)
        session.add(user)
    return user


def find_upload_by_uid(session: DBSession, uid: str) -> Upload | None:
    """The upload with this UID, or None (also for strings that aren't valid UIDs)."""
    try:
        parsed_uid = uuid.UUID(uid)
    except ValueError:
        return None
    return session.scalar(select(Upload).where(Upload.uid == parsed_uid))


def find_latest_upload(session: DBSession, filename: str, email: str) -> Upload | None:
    """The most recent upload with this filename by the user with this email, or None."""
    query = (
        select(Upload)
        .join(Upload.user)
        .where(User.email == email, Upload.filename == filename)
        .order_by(Upload.upload_time.desc(), Upload.id.desc())
        .limit(1)
    )
    return session.scalar(query)


def create_app(session_factory: sessionmaker | None = None, check_email_deliverability: bool = True) -> Flask:
    """Create the Flask app.

    Args:
        session_factory: Creates DB sessions. Defaults to the shared DB.
        check_email_deliverability: Check with DNS that upload emails can really receive mail.
    """
    app = Flask(__name__)
    app.config["MAX_CONTENT_LENGTH"] = MAX_UPLOAD_MB * 1024 * 1024
    app.json.ensure_ascii = False  # Keep non-English filenames and explanations readable.
    app.json.sort_keys = False
    session_factory = session_factory or Session

    @app.post("/upload")
    def upload() -> tuple[Response, int]:
        """Save an uploaded presentation, record it in the DB and return its UID."""
        file = request.files.get("file")
        if file is None or not file.filename:
            return _error("No file attached. Send the presentation in a form field named 'file'.", 400)
        if not file.filename.lower().endswith(ALLOWED_EXTENSION):
            return _error(f"Only {ALLOWED_EXTENSION} files are supported.", 400)

        email = request.form.get("email", "").strip() or None
        if email is not None:
            try:
                email = validate_email(email, check_deliverability=check_email_deliverability)
            except InvalidEmailError as error:
                return _error(f"Invalid email: {error}", 400)

        with session_factory() as session:
            user = get_or_create_user(session, email) if email else None
            new_upload = Upload(uid=uuid.uuid4(), filename=clean_filename(file.filename), user=user)
            try:
                save_file(file, new_upload.upload_path)
            except EmptyFileError as error:
                return _error(str(error), 400)
            session.add(new_upload)
            try:
                session.commit()
            except Exception:
                new_upload.upload_path.unlink(missing_ok=True)
                raise

        logger.info(
            "Upload saved: uid=%s filename='%s' email=%s",
            new_upload.uid.hex, new_upload.filename, email or "anonymous",
        )
        return jsonify(uid=new_upload.uid.hex), 201

    @app.get("/status")
    @app.get("/status/<uid>")
    def status(uid: str | None = None) -> tuple[Response, int]:
        """Status of an upload, by UID or by filename + email."""
        uid = (uid or request.args.get("uid", "")).strip()
        filename = request.args.get("filename", "").strip()
        email = request.args.get("email", "").strip()

        with session_factory() as session:
            if uid:
                found = find_upload_by_uid(session, uid)
            elif filename and email:
                found = find_latest_upload(session, clean_filename(filename), normalize_email(email))
            else:
                return _error("Provide either 'uid', or both 'filename' and 'email'.", 400)

            if found is None:
                logger.info("Status requested for an unknown upload (uid=%s filename=%s)", uid, filename)
                return jsonify(_not_found_details()), 404
            body = upload_details(found)
            body["explanation"] = found.load_explanation()

        logger.info("Status requested: uid=%s status=%s", body["uid"], body["status"])
        return jsonify(body), 200

    @app.get("/history")
    @app.get("/history/<email>")
    def history(email: str | None = None) -> tuple[Response, int]:
        """Summary of all uploads of a user, newest first."""
        email = (email or request.args.get("email", "")).strip()
        if not email:
            return _error("Provide an 'email' parameter.", 400)
        try:
            email = validate_email(email, check_deliverability=False)
        except InvalidEmailError as error:
            return _error(f"Invalid email: {error}", 400)

        with session_factory() as session:
            user = session.scalar(select(User).where(User.email == email))
            if user is None:
                return _error(f"No uploads found for {email}.", 404)
            uploads = session.scalars(
                select(Upload).where(Upload.user_id == user.id).order_by(Upload.upload_time.desc(), Upload.id.desc())
            )
            summary = [upload_details(upload) for upload in uploads]

        logger.info("History requested: email=%s uploads=%d", email, len(summary))
        return jsonify(summary), 200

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
