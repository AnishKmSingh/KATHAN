"""Tests for the root and health endpoints.

The database check is replaced (monkeypatched) so these tests run without
PostgreSQL. Real database connectivity is verified separately.
"""

import pytest
from fastapi.testclient import TestClient

from app.api.routes import health
from app.main import app

client = TestClient(app)


def test_root_returns_api_info() -> None:
    response = client.get("/")

    assert response.status_code == 200
    body = response.json()
    assert body["name"] == "KATHAN API"
    assert body["tagline"] == "From Statement to Verifiable Evidence"
    assert body["docs_url"] == "/docs"


@pytest.mark.parametrize(("db_ok", "expected"), [(True, "connected"), (False, "unavailable")])
def test_health_reports_backend_and_database_state(
    monkeypatch: pytest.MonkeyPatch, db_ok: bool, expected: str
) -> None:
    monkeypatch.setattr(health, "check_database_connection", lambda: db_ok)

    response = client.get("/health")

    assert response.status_code == 200
    body = response.json()
    assert body["status"] == "ok"
    assert body["service"] == "kathan-backend"
    assert body["database"] == expected


def test_cors_allows_frontend_origin() -> None:
    response = client.get("/health", headers={"Origin": "http://localhost:5173"})

    assert response.headers.get("access-control-allow-origin") == "http://localhost:5173"
