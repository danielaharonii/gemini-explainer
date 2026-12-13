"""Connection to the DB.

Importing this module creates ``engine`` (connected to the shared DB file) and
``Session``, a factory for sessions. Use sessions as context managers so they
are always closed::

    from db import Session

    with Session() as session:
        ...
        session.commit()
"""

from pathlib import Path

from sqlalchemy import create_engine, event
from sqlalchemy.engine import URL, Engine
from sqlalchemy.orm import sessionmaker

from db import config
from db.models import Base


def _configure_sqlite_connection(dbapi_connection, connection_record) -> None:
    """Turn on foreign keys (needed for ON DELETE CASCADE) and WAL mode on every new connection.

    WAL lets the Web API read the DB while the Explainer writes to it.
    """
    cursor = dbapi_connection.cursor()
    cursor.execute("PRAGMA foreign_keys = ON")
    cursor.execute("PRAGMA journal_mode = WAL")
    cursor.close()


def create_db_engine(path: Path | None = None) -> Engine:
    """Create an engine for an SQLite DB file (by default, the shared DB file)."""
    path = path or config.db_path()
    path.parent.mkdir(parents=True, exist_ok=True)
    engine = create_engine(URL.create("sqlite", database=str(path)))
    event.listen(engine, "connect", _configure_sqlite_connection)
    return engine


def create_session_factory(engine: Engine) -> sessionmaker:
    """A session factory for ``engine``.

    Objects stay usable after commit (``expire_on_commit=False``), so they can be
    read after their session is closed.
    """
    return sessionmaker(bind=engine, expire_on_commit=False)


def create_tables(engine: Engine) -> None:
    """Create the tables that don't exist yet. Safe to call every time a component starts."""
    Base.metadata.create_all(engine)


engine = create_db_engine()
Session = create_session_factory(engine)
