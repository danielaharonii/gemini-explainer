"""Tests for the DB schema: columns, defaults, constraints, cascades and Upload properties."""

import uuid
from datetime import datetime, timedelta, timezone

import pytest
from sqlalchemy import delete, select, text
from sqlalchemy.exc import IntegrityError, StatementError
from sqlalchemy.orm import sessionmaker

from db import Upload, UploadStatus, User, config
from tests.conftest import SystemDirs


def test_new_upload_gets_defaults(session_factory: sessionmaker) -> None:
    with session_factory() as session:
        upload = Upload(filename="lecture.pptx")
        session.add(upload)
        session.commit()

        assert upload.id is not None  # Auto-incremented, never set by us.
        assert isinstance(upload.uid, uuid.UUID)
        assert upload.status == UploadStatus.PENDING
        assert upload.upload_time.tzinfo is not None
        assert upload.finish_time is None
        assert upload.error_message is None
        assert upload.user is None and upload.is_anonymous


def test_ids_auto_increment(session_factory: sessionmaker) -> None:
    with session_factory() as session:
        first, second = Upload(filename="a.pptx"), Upload(filename="b.pptx")
        session.add_all([first, second])
        session.commit()
        assert second.id == first.id + 1


def test_status_is_stored_as_plain_text(session_factory: sessionmaker) -> None:
    with session_factory() as session:
        session.add(Upload(filename="lecture.pptx"))
        session.commit()
        assert session.execute(text("SELECT status FROM uploads")).scalar_one() == "pending"


def test_times_are_returned_in_utc(session_factory: sessionmaker) -> None:
    israel_time = datetime(2026, 12, 13, 13, 0, tzinfo=timezone(timedelta(hours=2)))
    with session_factory() as session:
        upload = Upload(filename="lecture.pptx", upload_time=israel_time)
        session.add(upload)
        session.commit()
        upload_id = upload.id

    with session_factory() as session:
        stored = session.get(Upload, upload_id)
        assert stored.upload_time == israel_time
        assert stored.upload_time.utcoffset() == timedelta(0)


def test_user_has_uploads(session_factory: sessionmaker) -> None:
    with session_factory() as session:
        user = User(email="student@gmail.com")
        user.uploads.append(Upload(filename="a.pptx"))
        user.uploads.append(Upload(filename="b.pptx"))
        session.add(user)
        session.commit()

        assert [upload.filename for upload in user.uploads] == ["a.pptx", "b.pptx"]
        assert user.uploads[0].user is user
        assert not user.uploads[0].is_anonymous


# --- Constraints --------------------------------------------------------------------------------

def _commit_fails(session_factory: sessionmaker, *objects: object) -> None:
    with session_factory() as session:
        session.add_all(objects)
        with pytest.raises((IntegrityError, StatementError)):
            session.commit()


def test_email_is_unique(session_factory: sessionmaker) -> None:
    with session_factory() as session:
        session.add(User(email="student@gmail.com"))
        session.commit()
    _commit_fails(session_factory, User(email="student@gmail.com"))


@pytest.mark.parametrize("email", [None, "Student@Gmail.com", "not-an-email"])
def test_invalid_emails_are_rejected(session_factory: sessionmaker, email: str | None) -> None:
    _commit_fails(session_factory, User(email=email))


@pytest.mark.parametrize("filename", [None, ""])
def test_filename_is_required(session_factory: sessionmaker, filename: str | None) -> None:
    _commit_fails(session_factory, Upload(filename=filename))


def test_uid_is_unique(session_factory: sessionmaker) -> None:
    uid = uuid.uuid4()
    with session_factory() as session:
        session.add(Upload(uid=uid, filename="a.pptx"))
        session.commit()
    _commit_fails(session_factory, Upload(uid=uid, filename="b.pptx"))


def test_unknown_status_is_rejected(session_factory: sessionmaker) -> None:
    with session_factory() as session:
        session.add(Upload(filename="a.pptx"))
        session.commit()
        with pytest.raises(IntegrityError):
            session.execute(text("UPDATE uploads SET status = 'banana'"))


def test_finished_upload_must_have_finish_time(session_factory: sessionmaker) -> None:
    _commit_fails(session_factory, Upload(filename="a.pptx", status=UploadStatus.DONE))


def test_unfinished_upload_cannot_have_finish_time(session_factory: sessionmaker) -> None:
    _commit_fails(session_factory, Upload(filename="a.pptx", finish_time=datetime.now(timezone.utc)))


def test_failed_upload_must_have_error_message(session_factory: sessionmaker) -> None:
    upload = Upload(filename="a.pptx", status=UploadStatus.FAILED, finish_time=datetime.now(timezone.utc))
    _commit_fails(session_factory, upload)


def test_upload_needs_existing_user(session_factory: sessionmaker) -> None:
    _commit_fails(session_factory, Upload(filename="a.pptx", user_id=12345))


# --- Cascades -----------------------------------------------------------------------------------

def _make_user_with_uploads(session_factory: sessionmaker) -> int:
    with session_factory() as session:
        user = User(email="student@gmail.com", uploads=[Upload(filename="a.pptx"), Upload(filename="b.pptx")])
        session.add_all([user, Upload(filename="anonymous.pptx")])
        session.commit()
        return user.id


def _remaining_filenames(session_factory: sessionmaker) -> list[str]:
    with session_factory() as session:
        return list(session.scalars(select(Upload.filename)))


def test_deleting_user_deletes_their_uploads(session_factory: sessionmaker) -> None:
    user_id = _make_user_with_uploads(session_factory)

    with session_factory() as session:
        session.delete(session.get(User, user_id))
        session.commit()

    assert _remaining_filenames(session_factory) == ["anonymous.pptx"]


def test_deleting_user_in_sql_deletes_their_uploads(session_factory: sessionmaker) -> None:
    """The cascade also works in the DB itself (ON DELETE CASCADE), not only through the ORM."""
    user_id = _make_user_with_uploads(session_factory)

    with session_factory() as session:
        session.execute(delete(User).where(User.id == user_id))
        session.commit()

    assert _remaining_filenames(session_factory) == ["anonymous.pptx"]


# --- Properties and status changes --------------------------------------------------------------

def test_paths_contain_only_the_uid(system_dirs: SystemDirs) -> None:
    upload = Upload(uid=uuid.uuid4(), filename="my lecture.pptx")

    assert upload.upload_path == system_dirs.uploads / f"{upload.uid.hex}.pptx"
    assert upload.output_path == system_dirs.outputs / f"{upload.uid.hex}.json"


def test_mark_done_sets_finish_time(session_factory: sessionmaker) -> None:
    with session_factory() as session:
        upload = Upload(filename="a.pptx")
        session.add(upload)
        session.commit()

        upload.mark_processing()
        assert upload.status == UploadStatus.PROCESSING and not upload.is_finished
        upload.mark_done()
        session.commit()

        assert upload.status == UploadStatus.DONE and upload.is_finished
        assert upload.finish_time >= upload.upload_time
        assert upload.processing_time >= timedelta(0)


def test_mark_failed_keeps_error_message(session_factory: sessionmaker) -> None:
    with session_factory() as session:
        upload = Upload(filename="a.pptx")
        session.add(upload)
        session.commit()

        upload.mark_failed("Gemini quota exceeded")
        session.commit()

        assert upload.status == UploadStatus.FAILED and upload.is_finished
        assert upload.error_message == "Gemini quota exceeded"
        assert upload.finish_time is not None


def test_load_explanation_only_when_done(session_factory: sessionmaker) -> None:
    with session_factory() as session:
        upload = Upload(uid=uuid.uuid4(), filename="a.pptx")
        session.add(upload)
        session.commit()
        upload.output_path.write_text('[{"slide_number": 1}]', encoding="utf-8")

        assert upload.load_explanation() is None  # Still pending.
        upload.mark_done()
        assert upload.load_explanation() == [{"slide_number": 1}]


def test_default_db_file_is_in_db_folder(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv(config.DB_PATH_ENV_VAR, raising=False)

    assert config.db_path() == config.PROJECT_ROOT / "db" / config.DB_FILE_NAME
