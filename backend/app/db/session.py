"""Database engine, sessions and connectivity check.

The engine is created lazily so the API can still start (and report the
problem) when PostgreSQL is not running.
"""

from collections.abc import Iterator
from functools import lru_cache

from sqlalchemy import Engine, create_engine, text
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.orm import Session, sessionmaker

from app.core.config import get_settings


@lru_cache
def get_engine() -> Engine:
    settings = get_settings()
    return create_engine(
        settings.database_url,
        pool_pre_ping=True,  # transparently replace dropped connections
        connect_args={"connect_timeout": 3},  # fail fast if the database is down
    )


@lru_cache
def get_sessionmaker() -> sessionmaker[Session]:
    return sessionmaker(bind=get_engine(), expire_on_commit=False)


def get_db() -> Iterator[Session]:
    """FastAPI dependency: one database session per request."""
    session = get_sessionmaker()()
    try:
        yield session
    finally:
        session.close()


def check_database_connection() -> bool:
    """Return True if a simple `SELECT 1` succeeds against PostgreSQL."""
    try:
        with get_engine().connect() as connection:
            connection.execute(text("SELECT 1"))
        return True
    except SQLAlchemyError:
        return False
