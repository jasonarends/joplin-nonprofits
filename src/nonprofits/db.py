from __future__ import annotations

from contextlib import contextmanager
from typing import Iterator

from sqlalchemy import Engine, create_engine, event
from sqlalchemy.pool import StaticPool
from sqlmodel import Session, SQLModel

from nonprofits.config import get_settings


def make_engine() -> Engine:
    """
    Create a SQLAlchemy engine from settings.

    For SQLite:
    - Enforce foreign keys.
    - Use check_same_thread=False to allow multi-context usage.
    """
    db_url = get_settings().db_url

    if db_url.startswith("sqlite"):
        engine = create_engine(
            db_url,
            connect_args={"check_same_thread": False},
            poolclass=StaticPool if db_url.endswith(":memory:") else None,
        )
        # Enable FK constraints for SQLite
        @event.listens_for(engine, "connect")
        def _set_sqlite_pragma(dbapi_conn, _):
            cursor = dbapi_conn.cursor()
            cursor.execute("PRAGMA foreign_keys=ON")
            cursor.close()
        return engine

    # Non-SQLite defaults
    return create_engine(db_url)


@contextmanager
def session_scope(engine: Engine) -> Iterator[Session]:
    """
    Context manager for a SQLModel Session with commit/rollback semantics.
    """
    with Session(engine, expire_on_commit=False) as session:
        try:
            yield session
            session.commit()
        except Exception:
            session.rollback()
            raise


def init_db(engine: Engine) -> None:
    """
    Create tables for all SQLModel models imported into metadata.

    In production we will manage schema via Alembic migrations;
    this helper is for the very first bootstrap and tests.
    """
    SQLModel.metadata.create_all(engine)
