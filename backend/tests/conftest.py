"""Test configuration.

Tests use a separate PostgreSQL database (`<POSTGRES_DB>_test`, created
automatically) and a temporary storage folder, so they never touch demo data.
"""

import os
import secrets
import tempfile
from collections.abc import Iterator

import pytest

_TMP = tempfile.mkdtemp(prefix="kathan-test-")
os.environ["POSTGRES_DB"] = os.environ.get("POSTGRES_DB", "kathan_db") + "_test"
os.environ["STORAGE_DIR"] = _TMP
os.environ["SECRET_KEY"] = secrets.token_hex(32)
os.environ["LLM_PROVIDER"] = "none"
os.environ["STT_PROVIDER"] = "none"
os.environ["SARVAM_API_KEY"] = ""  # tests never call Sarvam, even when the real key is in the environment
os.environ["SMTP_HOST"] = ""  # tests never send real email

from sqlalchemy import create_engine, text  # noqa: E402

from app.core.config import get_settings  # noqa: E402

get_settings.cache_clear()


def _ensure_test_database() -> bool:
    settings = get_settings()
    admin_url = settings.database_url.set(database="postgres")
    try:
        engine = create_engine(admin_url, isolation_level="AUTOCOMMIT", connect_args={"connect_timeout": 3})
        with engine.connect() as conn:
            exists = conn.scalar(text("SELECT 1 FROM pg_database WHERE datname = :n"), {"n": settings.postgres_db})
            if not exists:
                conn.execute(text(f'CREATE DATABASE "{settings.postgres_db}"'))
        engine.dispose()
        return True
    except Exception:  # noqa: BLE001
        return False


DB_AVAILABLE = _ensure_test_database()


@pytest.fixture()
def db_ready() -> Iterator[None]:
    if not DB_AVAILABLE:
        pytest.skip("PostgreSQL is not reachable; start it with `docker compose up -d db`.")
    import app.models  # noqa: F401
    from app.db.base import Base
    from app.db.session import get_engine

    engine = get_engine()
    assert str(engine.url.database).endswith("_test")
    with engine.begin() as conn:  # clears leftovers from older versions of the schema too
        conn.execute(text("DROP SCHEMA public CASCADE"))
        conn.execute(text("CREATE SCHEMA public"))
    Base.metadata.create_all(engine)
    yield


@pytest.fixture()
def client(db_ready: None):  # noqa: ANN201
    from fastapi.testclient import TestClient

    from app.db.session import get_sessionmaker
    from app.main import app
    from app.core.security import create_access_token
    from app.models import User

    with get_sessionmaker()() as db:
        user = User(email="officer@test.local", full_name="Test Investigator", badge_id="TEST-001", role="Investigator")
        db.add(user)
        db.commit()
        token, _ = create_access_token(user.id)
    c = TestClient(app)
    c.headers["Authorization"] = f"Bearer {token}"
    return c
