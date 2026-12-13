"""Tests for the Web API endpoints, using Flask's test client and a test DB."""

import io
import json
import uuid

import pytest
from flask.testing import FlaskClient
from sqlalchemy import func, select
from sqlalchemy.orm import sessionmaker

from db import Upload, UploadStatus, User
from tests.conftest import DEMO_PPTX, SystemDirs, add_upload, get_upload, set_status
from web_api.app import create_app


@pytest.fixture
def api(session_factory: sessionmaker) -> FlaskClient:
    return create_app(session_factory, check_email_deliverability=False).test_client()


def post_file(api: FlaskClient, content: bytes, filename: str, email: str | None = None):
    data = {"file": (io.BytesIO(content), filename)}
    if email is not None:
        data["email"] = email
    return api.post("/upload", data=data, content_type="multipart/form-data")


def upload_demo(api: FlaskClient, filename: str = "lecture.pptx", email: str | None = None) -> str:
    response = post_file(api, DEMO_PPTX.read_bytes(), filename, email)
    assert response.status_code == 201, response.get_json()
    return response.get_json()["uid"]


def count(session_factory: sessionmaker, model: type) -> int:
    with session_factory() as session:
        return session.scalar(select(func.count()).select_from(model))


# --- Upload -------------------------------------------------------------------------------------

def test_upload_returns_uid(api: FlaskClient) -> None:
    response = post_file(api, DEMO_PPTX.read_bytes(), "lecture.pptx")

    assert response.status_code == 201
    body = response.get_json()
    assert list(body) == ["uid"]
    assert uuid.UUID(body["uid"]).hex == body["uid"]


def test_upload_is_saved_in_db_and_file_named_by_uid(
    api: FlaskClient, session_factory: sessionmaker, system_dirs: SystemDirs
) -> None:
    uid = upload_demo(api, "lecture_1.pptx")

    upload = get_upload(session_factory, uid)
    assert upload.filename == "lecture_1.pptx"
    assert upload.status == UploadStatus.PENDING
    assert upload.upload_time is not None and upload.finish_time is None
    assert [path.name for path in system_dirs.uploads.iterdir()] == [f"{uid}.pptx"]
    assert upload.upload_path.read_bytes() == DEMO_PPTX.read_bytes()


def test_upload_without_email_is_anonymous(api: FlaskClient, session_factory: sessionmaker) -> None:
    uid = upload_demo(api)

    assert get_upload(session_factory, uid).user_id is None
    assert count(session_factory, User) == 0


def test_upload_with_email_creates_user(api: FlaskClient, session_factory: sessionmaker) -> None:
    uid = upload_demo(api, email="  Student@Gmail.com ")

    with session_factory() as session:
        upload = session.scalar(select(Upload).where(Upload.uid == uuid.UUID(uid)))
        assert upload.user.email == "student@gmail.com"


def test_uploads_with_same_email_share_one_user(api: FlaskClient, session_factory: sessionmaker) -> None:
    upload_demo(api, "a.pptx", email="student@gmail.com")
    upload_demo(api, "b.pptx", email="STUDENT@gmail.com")

    assert count(session_factory, User) == 1
    with session_factory() as session:
        user = session.scalar(select(User))
        assert sorted(upload.filename for upload in user.uploads) == ["a.pptx", "b.pptx"]


@pytest.mark.parametrize("email", ["not-an-email", "student@", "two@@gmail.com", "a b@gmail.com"])
def test_upload_rejects_invalid_email(api: FlaskClient, session_factory: sessionmaker, email: str) -> None:
    response = post_file(api, DEMO_PPTX.read_bytes(), "lecture.pptx", email)

    assert response.status_code == 400
    assert "Invalid email" in response.get_json()["error"]
    assert count(session_factory, Upload) == 0


def test_upload_rejects_disposable_email(api: FlaskClient, session_factory: sessionmaker) -> None:
    response = post_file(api, DEMO_PPTX.read_bytes(), "lecture.pptx", "someone@mailinator.com")

    assert response.status_code == 400
    assert "Disposable" in response.get_json()["error"]
    assert count(session_factory, User) == 0


def test_upload_without_file_is_rejected(api: FlaskClient) -> None:
    response = api.post("/upload")

    assert response.status_code == 400
    assert "error" in response.get_json()


@pytest.mark.parametrize("filename", ["notes.txt", "slides.ppt", "pptx"])
def test_upload_rejects_non_pptx_files(
    api: FlaskClient, session_factory: sessionmaker, system_dirs: SystemDirs, filename: str
) -> None:
    response = post_file(api, b"content", filename)

    assert response.status_code == 400
    assert list(system_dirs.uploads.iterdir()) == []
    assert count(session_factory, Upload) == 0


def test_upload_rejects_empty_file(api: FlaskClient, session_factory: sessionmaker, system_dirs: SystemDirs) -> None:
    response = post_file(api, b"", "empty.pptx", email="student@gmail.com")

    assert response.status_code == 400
    assert list(system_dirs.uploads.iterdir()) == []
    assert count(session_factory, Upload) == 0
    assert count(session_factory, User) == 0


def test_upload_cleans_filename(api: FlaskClient, session_factory: sessionmaker) -> None:
    uid = upload_demo(api, "../../secret/הרצאה 1.pptx")

    assert get_upload(session_factory, uid).filename == "הרצאה 1.pptx"


# --- Status by UID ------------------------------------------------------------------------------

def test_status_is_pending_right_after_upload(api: FlaskClient) -> None:
    uid = upload_demo(api, "lecture.pptx")

    response = api.get(f"/status/{uid}")

    assert response.status_code == 200
    body = response.get_json()
    assert body["uid"] == uid
    assert body["status"] == "pending"
    assert body["filename"] == "lecture.pptx"
    assert body["timestamp"].endswith("+00:00")
    assert body["finish_time"] is None
    assert body["error"] is None
    assert body["explanation"] is None


def test_status_while_processing(api: FlaskClient, session_factory: sessionmaker) -> None:
    upload = add_upload(session_factory)
    set_status(session_factory, upload.uid, UploadStatus.PROCESSING)

    assert api.get(f"/status/{upload.uid.hex}").get_json()["status"] == "processing"


def test_status_when_done_reads_explanation_from_file(api: FlaskClient, session_factory: sessionmaker) -> None:
    upload = add_upload(session_factory)
    explanation = [{"slide_number": 1, "explanation": "Hello"}]
    upload.output_path.write_text(json.dumps(explanation), encoding="utf-8")
    set_status(session_factory, upload.uid, UploadStatus.DONE)

    body = api.get(f"/status/{upload.uid.hex}").get_json()

    assert body["status"] == "done"
    assert body["explanation"] == explanation
    assert body["finish_time"] is not None


def test_status_when_failed_shows_error(api: FlaskClient, session_factory: sessionmaker) -> None:
    upload = add_upload(session_factory)
    set_status(session_factory, upload.uid, UploadStatus.FAILED, error="Gemini quota exceeded")

    body = api.get(f"/status/{upload.uid.hex}").get_json()

    assert body["status"] == "failed"
    assert body["error"] == "Gemini quota exceeded"
    assert body["finish_time"] is not None
    assert body["explanation"] is None


def test_status_accepts_uid_as_query_parameter(api: FlaskClient) -> None:
    uid = upload_demo(api)

    assert api.get("/status", query_string={"uid": uid}).get_json()["status"] == "pending"


@pytest.mark.parametrize("uid", [uuid.uuid4().hex, "not-a-uid", "../../etc", "*"])
def test_status_of_unknown_uid_is_404(api: FlaskClient, uid: str) -> None:
    upload_demo(api)

    response = api.get("/status", query_string={"uid": uid})

    assert response.status_code == 404
    body = response.get_json()
    assert body["status"] == "not found"
    assert body["uid"] is None and body["filename"] is None and body["explanation"] is None


# --- Status by filename + email -----------------------------------------------------------------

def test_status_by_filename_returns_latest_upload(api: FlaskClient) -> None:
    upload_demo(api, "lecture.pptx", email="student@gmail.com")
    latest = upload_demo(api, "lecture.pptx", email="student@gmail.com")
    upload_demo(api, "other.pptx", email="student@gmail.com")

    response = api.get("/status", query_string={"filename": "lecture.pptx", "email": "Student@gmail.com"})

    assert response.status_code == 200
    assert response.get_json()["uid"] == latest


def test_status_by_filename_only_searches_that_users_uploads(api: FlaskClient) -> None:
    upload_demo(api, "lecture.pptx", email="someone.else@gmail.com")
    upload_demo(api, "lecture.pptx")  # Anonymous.

    response = api.get("/status", query_string={"filename": "lecture.pptx", "email": "student@gmail.com"})

    assert response.status_code == 404


@pytest.mark.parametrize("query", [{}, {"filename": "lecture.pptx"}, {"email": "student@gmail.com"}])
def test_status_without_enough_parameters_is_400(api: FlaskClient, query: dict) -> None:
    response = api.get("/status", query_string=query)

    assert response.status_code == 400
    assert "error" in response.get_json()


# --- History ------------------------------------------------------------------------------------

def test_history_lists_users_uploads_newest_first(api: FlaskClient, session_factory: sessionmaker) -> None:
    first = upload_demo(api, "a.pptx", email="student@gmail.com")
    second = upload_demo(api, "b.pptx", email="student@gmail.com")
    upload_demo(api, "c.pptx", email="someone.else@gmail.com")
    set_status(session_factory, uuid.UUID(first), UploadStatus.FAILED, error="Broken file")

    response = api.get("/history", query_string={"email": "student@gmail.com"})

    assert response.status_code == 200
    history = response.get_json()
    assert [item["uid"] for item in history] == [second, first]
    assert history[1]["status"] == "failed" and history[1]["error"] == "Broken file"
    assert set(history[0]) == {"uid", "status", "filename", "timestamp", "finish_time", "error"}


def test_history_accepts_email_in_path(api: FlaskClient) -> None:
    upload_demo(api, email="student@gmail.com")

    assert len(api.get("/history/student@gmail.com").get_json()) == 1


def test_history_of_unknown_email_is_404(api: FlaskClient) -> None:
    response = api.get("/history", query_string={"email": "nobody@gmail.com"})

    assert response.status_code == 404
    assert "error" in response.get_json()


@pytest.mark.parametrize("query", [{}, {"email": ""}, {"email": "not-an-email"}])
def test_history_rejects_bad_input(api: FlaskClient, query: dict) -> None:
    assert api.get("/history", query_string=query).status_code == 400


# --- Misc ---------------------------------------------------------------------------------------

def test_unknown_route_returns_json_error(api: FlaskClient) -> None:
    response = api.get("/nope")

    assert response.status_code == 404
    assert "error" in response.get_json()


def test_health(api: FlaskClient) -> None:
    assert api.get("/health").get_json() == {"status": "ok"}
