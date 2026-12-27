"""SQLAlchemy engine and session factory for SQLite."""

from __future__ import annotations

from pathlib import Path

from sqlalchemy import create_engine, event, inspect, text
from sqlalchemy.engine import Engine
from sqlalchemy.orm import Session, sessionmaker

from backend.harness.config import DB_PATH
from backend.harness.db.models import Base


_engine: Engine | None = None
SessionLocal: sessionmaker[Session] | None = None


def _project_root() -> Path:
    return Path(__file__).resolve().parent.parent.parent.parent


def db_file() -> Path:
    path = Path(DB_PATH)
    if not path.is_absolute():
        path = _project_root() / path
    path.parent.mkdir(parents=True, exist_ok=True)
    return path


def get_engine() -> Engine:
    global _engine, SessionLocal
    if _engine is None:
        url = f"sqlite:///{db_file()}"
        _engine = create_engine(
            url,
            connect_args={"check_same_thread": False},
            future=True,
        )

        @event.listens_for(_engine, "connect")
        def _set_sqlite_pragmas(dbapi_connection, _connection_record) -> None:
            cursor = dbapi_connection.cursor()
            cursor.execute("PRAGMA foreign_keys=ON")
            cursor.execute("PRAGMA journal_mode=WAL")
            cursor.close()

        SessionLocal = sessionmaker(
            bind=_engine, autoflush=False, autocommit=False, future=True
        )
    return _engine


def init_db() -> None:
    engine = get_engine()
    Base.metadata.create_all(engine)
    _add_missing_columns(engine)


def _add_missing_columns(engine: Engine) -> None:
    """create_all makes missing tables, but does not change existing ones."""
    columns = {column["name"] for column in inspect(engine).get_columns("user_settings")}
    for name in ("image_model", "browser_mode"):
        if name not in columns:
            with engine.begin() as connection:
                connection.execute(text(f"ALTER TABLE user_settings ADD COLUMN {name} VARCHAR"))


def reset_engine() -> None:
    """Drop the cached engine. Used by tests that point DB_PATH at a temp file."""
    global _engine, SessionLocal
    if _engine is not None:
        _engine.dispose()
    _engine = None
    SessionLocal = None


def get_session() -> Session:
    get_engine()
    assert SessionLocal is not None
    return SessionLocal()
