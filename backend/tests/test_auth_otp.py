"""Email one-time-code sign-up and sign-in."""

import pytest
from fastapi.testclient import TestClient


@pytest.fixture()
def anon(db_ready: None, monkeypatch: pytest.MonkeyPatch):  # noqa: ANN201
    """An unauthenticated client; emailed codes are captured instead of sent."""
    from app.main import app
    from app.services import mailer

    outbox: list[dict] = []

    def fake_send(to: str, name: str, code: str, purpose: str) -> str:
        outbox.append({"to": to, "name": name, "code": code, "purpose": purpose})
        return "email"

    monkeypatch.setattr(mailer, "send_otp", fake_send)
    c = TestClient(app)
    c.outbox = outbox  # type: ignore[attr-defined]
    return c


def _signup(c: TestClient, email: str = "Asha.Rao@Example.org", inv: str = "diu-2041") -> dict:
    r = c.post("/api/auth/signup/request-otp", json={"investigator_id": inv, "full_name": "  Asha   Rao ", "email": email})
    assert r.status_code == 200, r.text
    return r.json()


def test_signup_then_login_with_email_code(anon: TestClient, monkeypatch: pytest.MonkeyPatch) -> None:
    ch = _signup(anon)
    assert ch["purpose"] == "signup" and ch["delivery"] == "email"
    assert ch["email_masked"].startswith("as") and "asha.rao" not in ch["email_masked"]
    sent = anon.outbox[-1]  # type: ignore[attr-defined]
    assert sent["to"] == "asha.rao@example.org" and len(sent["code"]) == 6

    r = anon.post("/api/auth/verify-otp", json={"challenge_id": ch["challenge_id"], "code": sent["code"]})
    assert r.status_code == 200, r.text
    body = r.json()
    assert body["user"]["badge_id"] == "DIU-2041" and body["user"]["full_name"] == "Asha Rao"
    me = anon.get("/api/auth/me", headers={"Authorization": f"Bearer {body['access_token']}"})
    assert me.status_code == 200

    # The code is single-use.
    again = anon.post("/api/auth/verify-otp", json={"challenge_id": ch["challenge_id"], "code": sent["code"]})
    assert again.status_code == 400

    # Duplicate sign-up is refused, by email or by Investigator ID.
    assert anon.post("/api/auth/signup/request-otp", json={"investigator_id": "X-9", "full_name": "B", "email": "asha.rao@example.org"}).status_code in (409, 422)
    assert anon.post("/api/auth/signup/request-otp", json={"investigator_id": "DIU-2041", "full_name": "Ben", "email": "ben@example.org"}).status_code == 409

    # Sign in by Investigator ID (case-insensitive).
    r = anon.post("/api/auth/login/request-otp", json={"identifier": "diu-2041"})
    assert r.status_code == 200, r.text
    code = anon.outbox[-1]["code"]  # type: ignore[attr-defined]
    r = anon.post("/api/auth/verify-otp", json={"challenge_id": r.json()["challenge_id"], "code": code})
    assert r.status_code == 200 and r.json()["user"]["email"] == "asha.rao@example.org"

    audit = anon.get("/api/audit", headers={"Authorization": f"Bearer {r.json()['access_token']}"}).json()
    actions = {e["action"] for e in audit["items"]}
    assert {"user.signup", "user.login"} <= actions


def test_wrong_code_attempts_and_cooldown(anon: TestClient) -> None:
    ch = _signup(anon, email="kiran@example.org", inv="DIU-7")
    real = anon.outbox[-1]["code"]  # type: ignore[attr-defined]
    wrong = "000000" if real != "000000" else "111111"
    r = anon.post("/api/auth/verify-otp", json={"challenge_id": ch["challenge_id"], "code": wrong})
    assert r.status_code == 400 and "4 attempts left" in r.json()["detail"]

    # Re-sending immediately is rate limited.
    r = anon.post("/api/auth/signup/request-otp", json={"investigator_id": "DIU-7", "full_name": "Kiran", "email": "kiran@example.org"})
    assert r.status_code == 429

    for _ in range(4):
        anon.post("/api/auth/verify-otp", json={"challenge_id": ch["challenge_id"], "code": wrong})
    r = anon.post("/api/auth/verify-otp", json={"challenge_id": ch["challenge_id"], "code": real})
    assert r.status_code == 400  # locked after 5 wrong attempts, even with the right code


def test_unknown_account_and_removed_logins(anon: TestClient) -> None:
    assert anon.post("/api/auth/login/request-otp", json={"identifier": "nobody@example.org"}).status_code == 404
    assert anon.post("/api/auth/demo").status_code in (404, 405)
    assert anon.post("/api/auth/login", json={"email": "a@b.c", "password": "x"}).status_code in (404, 405)


def test_seed_account_cannot_sign_in(anon: TestClient) -> None:
    from app.db.session import get_sessionmaker
    from app.services.users import SEED_ACCOUNT_EMAIL, ensure_seed_account

    with get_sessionmaker()() as db:
        ensure_seed_account(db)
        db.commit()
    assert anon.post("/api/auth/login/request-otp", json={"identifier": SEED_ACCOUNT_EMAIL}).status_code == 400


def test_dev_console_delivery_when_email_not_configured(db_ready: None, capsys: pytest.CaptureFixture[str]) -> None:
    from app.core.config import get_settings
    from app.services import mailer

    assert not get_settings().email_configured
    assert mailer.send_otp("x@example.org", "X", "123456", "login") == "console"
    assert "EMAIL NOT CONFIGURED" in capsys.readouterr().out
