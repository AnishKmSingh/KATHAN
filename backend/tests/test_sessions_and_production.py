"""Signing out on the server, and the checks that apply when KATHAN runs online."""

from datetime import UTC, datetime, timedelta

import jwt
import pytest
from fastapi.testclient import TestClient
from pydantic import SecretStr


def _second_session(client: TestClient) -> dict[str, str]:
    from app.core.security import create_access_token

    token, _ = create_access_token(client.get("/api/auth/me").json()["id"])
    return {"Authorization": f"Bearer {token}"}


def test_sign_out_ends_this_session_only(client: TestClient) -> None:
    other_device = _second_session(client)
    assert client.post("/api/auth/logout").status_code == 200
    r = client.get("/api/cases")
    assert r.status_code == 401 and "signed out" in r.json()["detail"]
    assert client.post("/api/auth/logout").status_code == 401
    assert client.get("/api/cases", headers=other_device).status_code == 200


def test_expired_sign_outs_are_cleaned_up(client: TestClient) -> None:
    from sqlalchemy import select

    from app.db.session import get_sessionmaker
    from app.models import RevokedSession

    with get_sessionmaker()() as db:
        db.add(RevokedSession(id="old", expires_at=datetime.now(UTC) - timedelta(minutes=1)))
        db.commit()
        client.post("/api/auth/logout")
        ids = list(db.scalars(select(RevokedSession.id)))
    assert len(ids) == 1 and ids != ["old"]


def test_token_that_cannot_be_signed_out_is_refused(client: TestClient) -> None:
    from app.core.security import _secret

    uid = client.get("/api/auth/me").json()["id"]
    token = jwt.encode({"sub": uid, "exp": datetime.now(UTC) + timedelta(hours=1)}, _secret(), algorithm="HS256")
    assert client.get("/api/auth/me", headers={"Authorization": f"Bearer {token}"}).status_code == 401


GOOD = {
    "app_env": "production",
    "secret_key": SecretStr("a1" * 32),
    "postgres_password": SecretStr("long-enough-password"),
    "smtp_host": "smtp.example.org",
    "smtp_username": "kathan@example.org",
    "smtp_password": SecretStr("x"),
    "allowed_email_domains": "police.gov.in",
}


@pytest.mark.parametrize(
    "change,named",
    [
        ({}, None),
        ({"allowed_email_domains": "*"}, None),
        ({"allowed_email_domains": " "}, "ALLOWED_EMAIL_DOMAINS"),
        ({"secret_key": SecretStr("replace-with-a-long-random-string-please")}, "SECRET_KEY"),
        ({"secret_key": SecretStr("short")}, "SECRET_KEY"),
        ({"postgres_password": SecretStr("replace-with-a-strong-password")}, "POSTGRES_PASSWORD"),
        ({"smtp_password": SecretStr("")}, "SMTP_HOST"),
    ],
)
def test_production_refuses_unsafe_settings(monkeypatch: pytest.MonkeyPatch, change: dict, named: str | None) -> None:
    from app.core.config import get_settings
    from app.main import create_app

    for key, value in {**GOOD, **change}.items():
        monkeypatch.setattr(get_settings(), key, value)
    if named is None:
        assert create_app().openapi_url is None  # API docs are not public online
    else:
        with pytest.raises(RuntimeError, match=named) as err:
            create_app()
        assert "short" not in str(err.value)
        monkeypatch.setattr(get_settings(), "app_env", "development")
        create_app()  # the same settings are fine on a laptop


def test_individual_addresses_can_be_allowed(client: TestClient, monkeypatch: pytest.MonkeyPatch) -> None:
    from app.core.config import get_settings

    monkeypatch.setattr(get_settings(), "allowed_email_domains", "asha@gmail.com, police.gov.in")
    for email, status in [("stranger@gmail.com", 403), ("xasha@gmail.com", 403), ("Asha@gmail.com", 200), ("x@police.gov.in", 200)]:
        r = client.post("/api/auth/signup/request-otp", json={"investigator_id": "NEW-1", "full_name": "New Person", "email": email, "password": "Teal-Lantern-42"})
        assert r.status_code == status, email
        if status == 403:
            assert "asha" not in r.json()["detail"].lower()  # does not reveal who is allowed
    assert client.get("/api/system/config").json()["email_otp"]["allowed_domains"] == ["police.gov.in"]


def test_one_network_cannot_request_endless_codes(client: TestClient, monkeypatch: pytest.MonkeyPatch) -> None:
    from app.core import ratelimit
    from app.core.config import get_settings
    from app.services import mailer

    monkeypatch.setattr(mailer, "send_otp", lambda *a, **k: "email")
    monkeypatch.setattr(get_settings(), "otp_requests_per_address_hour", 3)

    def request(i: int) -> int:
        body = {"investigator_id": f"ID-{i}", "full_name": "New Person", "email": f"p{i}@example.org", "password": "Teal-Lantern-42"}
        return client.post("/api/auth/signup/request-otp", json=body).status_code

    assert [request(i) for i in range(5)] == [200] * 5  # not limited in development
    monkeypatch.setattr(get_settings(), "app_env", "production")
    ratelimit._requests.clear()
    assert [request(i) for i in range(5, 10)] == [200, 200, 200, 429, 429]
    ratelimit._requests.clear()
