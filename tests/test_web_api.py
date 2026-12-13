"""Tests for the Web API endpoints, using Flask's test client."""

import io
import json
import re
import uuid
from pathlib import Path

import pytest
from flask.testing import FlaskClient

from tests.conftest import DEMO_PPTX, SystemDirs
from web_api.app import create_app

STORED_NAME = re.compile(r"^(\d{8}T\d{6}Z)_([0-9a-f]{32})_(.+)$")


@pytest.fixture
def api(system_dirs: SystemDirs) -> FlaskClient:
    return create_app(system_dirs.uploads, system_dirs.outputs).test_client()


def post_file(api: FlaskClient, content: bytes, filename: str):
    return api.post("/upload", data={"file": (io.BytesIO(content), filename)}, content_type="multipart/form-data")


def upload_demo(api: FlaskClient, filename: str = "lecture_1.pptx") -> str:
    response = post_file(api, DEMO_PPTX.read_bytes(), filename)
    assert response.status_code == 201
    return response.get_json()["uid"]


def stored_files(folder: Path) -> list[Path]:
    return list(folder.iterdir())


# --- Upload -------------------------------------------------------------------------------------

def test_upload_returns_uid(api: FlaskClient) -> None:
    response = post_file(api, DEMO_PPTX.read_bytes(), "lecture.pptx")

    assert response.status_code == 201
    body = response.get_json()
    assert list(body) == ["uid"]
    assert uuid.UUID(body["uid"]).hex == body["uid"]


def test_upload_saves_file_with_timestamp_uid_and_original_name(api: FlaskClient, system_dirs: SystemDirs) -> None:
    uid = upload_demo(api, "lecture_1.pptx")

    [saved] = stored_files(system_dirs.uploads)
    match = STORED_NAME.match(saved.name)
    assert match, saved.name
    assert match.group(2) == uid
    assert match.group(3) == "lecture_1.pptx"
    assert saved.read_bytes() == DEMO_PPTX.read_bytes()


def test_each_upload_gets_its_own_uid(api: FlaskClient, system_dirs: SystemDirs) -> None:
    first, second = upload_demo(api, "same.pptx"), upload_demo(api, "same.pptx")

    assert first != second
    assert len(stored_files(system_dirs.uploads)) == 2


def test_upload_without_file_is_rejected(api: FlaskClient) -> None:
    response = api.post("/upload")

    assert response.status_code == 400
    assert "error" in response.get_json()


@pytest.mark.parametrize("filename", ["notes.txt", "slides.ppt", "pptx"])
def test_upload_rejects_non_pptx_files(api: FlaskClient, system_dirs: SystemDirs, filename: str) -> None:
    response = post_file(api, b"content", filename)

    assert response.status_code == 400
    assert stored_files(system_dirs.uploads) == []


def test_upload_rejects_empty_file(api: FlaskClient, system_dirs: SystemDirs) -> None:
    response = post_file(api, b"", "empty.pptx")

    assert response.status_code == 400
    assert stored_files(system_dirs.uploads) == []


def test_upload_strips_directories_and_keeps_hebrew_names(api: FlaskClient, system_dirs: SystemDirs) -> None:
    uid = upload_demo(api, "../../secret/הרצאה 1.pptx")

    [saved] = stored_files(system_dirs.uploads)
    assert saved.parent == system_dirs.uploads
    assert api.get(f"/status/{uid}").get_json()["filename"] == "הרצאה 1.pptx"


# --- Status -------------------------------------------------------------------------------------

def test_status_is_pending_right_after_upload(api: FlaskClient) -> None:
    uid = upload_demo(api, "lecture.pptx")

    response = api.get(f"/status/{uid}")

    assert response.status_code == 200
    body = response.get_json()
    assert body["status"] == "pending"
    assert body["filename"] == "lecture.pptx"
    assert body["explanation"] is None
    assert body["timestamp"].endswith("+00:00")


def test_status_is_done_once_output_exists(api: FlaskClient, system_dirs: SystemDirs) -> None:
    uid = upload_demo(api, "lecture.pptx")
    [saved] = stored_files(system_dirs.uploads)
    output = [{"slide_number": 1, "explanation": "Hello"}]
    (system_dirs.outputs / f"{saved.stem}.json").write_text(json.dumps(output), encoding="utf-8")

    body = api.get(f"/status/{uid}").get_json()

    assert body["status"] == "done"
    assert body["explanation"] == output  # Parsed JSON, not the file itself.


def test_status_accepts_uid_as_query_parameter(api: FlaskClient) -> None:
    uid = upload_demo(api)

    assert api.get("/status", query_string={"uid": uid}).get_json()["status"] == "pending"


@pytest.mark.parametrize("uid", [uuid.uuid4().hex, "not-a-uid", "../../etc", "*"])
def test_status_of_unknown_uid_is_404(api: FlaskClient, uid: str) -> None:
    upload_demo(api)  # Make sure a wildcard-like UID can't match an existing upload.

    response = api.get("/status", query_string={"uid": uid})

    assert response.status_code == 404
    assert response.get_json() == {"status": "not found", "filename": None, "timestamp": None, "explanation": None}


def test_status_of_unknown_uid_in_path_is_404(api: FlaskClient) -> None:
    response = api.get(f"/status/{uuid.uuid4().hex}")

    assert response.status_code == 404
    assert response.get_json()["status"] == "not found"


def test_unknown_route_returns_json_error(api: FlaskClient) -> None:
    response = api.get("/nope")

    assert response.status_code == 404
    assert "error" in response.get_json()


def test_health(api: FlaskClient) -> None:
    assert api.get("/health").get_json() == {"status": "ok"}
