"""Password sign-in: the email is confirmed once at sign-up, then the password is used."""

import pytest
from fastapi.testclient import TestClient

from tests.test_auth_otp import anon  # noqa: F401  (fixture: unauthenticated client with a captured outbox)

PW = "Teal-Lantern-42"


def _signup(c: TestClient, password: str = PW) -> dict:
    body = {"investigator_id": "DIU-2041", "full_name": "Asha Rao", "email": "asha.rao@example.org", "password": password}
    r = c.post("/api/auth/signup/request-otp", json=body)
    assert r.status_code == 200, r.text
    r = c.post("/api/auth/verify-otp", json={"challenge_id": r.json()["challenge_id"], "code": c.outbox[-1]["code"]})  # type: ignore[attr-defined]
    assert r.status_code == 200, r.text
    return r.json()


def _login(c: TestClient, identifier: str = "asha.rao@example.org", password: str = PW):  # noqa: ANN202
    return c.post("/api/auth/login", json={"identifier": identifier, "password": password})


def _auth(token: str) -> dict:
    return {"Authorization": f"Bearer {token}"}


def test_signup_once_with_a_code_then_password_only(anon: TestClient) -> None:  # noqa: F811
    first = _signup(anon)
    assert first["user"]["has_password"] is True
    assert "password_hash" not in first["user"]
    sent = len(anon.outbox)  # type: ignore[attr-defined]

    for ident in ("asha.rao@example.org", "ASHA.RAO@example.org", "diu-2041", "DIU-2041"):
        r = _login(anon, ident)
        assert r.status_code == 200, r.text
        assert anon.get("/api/auth/me", headers=_auth(r.json()["access_token"])).status_code == 200
    assert len(anon.outbox) == sent  # type: ignore[attr-defined]  # no email for a password sign-in

    actions = [(a["action"], a["summary"]) for a in anon.get("/api/audit", headers=_auth(r.json()["access_token"])).json()["items"]]
    assert ("user.login", "Asha Rao signed in (password)") in actions


def test_the_password_is_stored_only_as_a_hash(anon: TestClient) -> None:  # noqa: F811
    from sqlalchemy import select

    from app.db.session import get_sessionmaker
    from app.models import OtpChallenge, User

    _signup(anon)
    with get_sessionmaker()() as db:
        user = db.scalar(select(User))
        assert user.password_hash.startswith("pbkdf2_sha256$600000$") and PW not in user.password_hash
        assert all(ch.password_hash is None for ch in db.scalars(select(OtpChallenge)))  # copied to the account, then cleared


@pytest.mark.parametrize(
    ("password", "message"),
    [
        ("short-1", "at least 10"),
        ("aaaaaaaaaaaa", "too easy"),
        ("my-diu-2041-pass", "Investigator ID"),
        ("asha.rao-secret", "name, email"),
        ("password123", "too common"),
    ],
)
def test_weak_passwords_are_refused_before_any_email(anon: TestClient, password: str, message: str) -> None:  # noqa: F811
    body = {"investigator_id": "DIU-2041", "full_name": "Asha Rao", "email": "asha.rao@example.org", "password": password}
    r = anon.post("/api/auth/signup/request-otp", json=body)
    assert r.status_code == 422 and message in r.json()["detail"], r.text
    assert anon.outbox == []  # type: ignore[attr-defined]


def test_wrong_password_and_unknown_account_get_the_same_answer(anon: TestClient) -> None:  # noqa: F811
    _signup(anon)
    wrong = _login(anon, password="Wrong-Lantern-42")
    unknown = _login(anon, identifier="nobody@example.org")
    assert wrong.status_code == unknown.status_code == 401
    assert wrong.json() == unknown.json()


def test_password_sign_in_pauses_after_five_wrong_tries(anon: TestClient) -> None:  # noqa: F811
    _signup(anon)
    codes = [_login(anon, password=f"Wrong-Lantern-{i}").status_code for i in range(5)]
    assert codes == [401, 401, 401, 401, 429]
    r = _login(anon)  # even the right password waits
    assert r.status_code == 429 and "email code" in r.json()["detail"]

    # An emailed code still works, and lifts the pause.
    ch = anon.post("/api/auth/login/request-otp", json={"identifier": "DIU-2041"}).json()["challenge_id"]
    assert anon.post("/api/auth/verify-otp", json={"challenge_id": ch, "code": anon.outbox[-1]["code"]}).status_code == 200  # type: ignore[attr-defined]
    assert _login(anon).status_code == 200


def test_a_correct_password_resets_the_count(anon: TestClient) -> None:  # noqa: F811
    _signup(anon)
    for _ in range(2):
        for i in range(4):
            assert _login(anon, password=f"Wrong-Lantern-{i}").status_code == 401
        assert _login(anon).status_code == 200


def test_existing_accounts_without_a_password(anon: TestClient) -> None:  # noqa: F811
    from app.db.session import get_sessionmaker
    from app.models import User

    with get_sessionmaker()() as db:
        db.add(User(email="old@example.org", full_name="Old Account", badge_id="OLD-1", role="Investigator"))
        db.commit()
    r = _login(anon, "OLD-1")
    assert r.status_code == 401 and "no password yet" in r.json()["detail"]

    ch = anon.post("/api/auth/login/request-otp", json={"identifier": "OLD-1"}).json()["challenge_id"]
    session = anon.post("/api/auth/verify-otp", json={"challenge_id": ch, "code": anon.outbox[-1]["code"]}).json()  # type: ignore[attr-defined]
    assert session["user"]["has_password"] is False
    r = anon.post("/api/auth/password", json={"new_password": PW}, headers=_auth(session["access_token"]))  # no current password needed
    assert r.status_code == 200 and r.json()["user"]["has_password"] is True
    assert _login(anon, "OLD-1").status_code == 200


def test_changing_the_password_signs_out_other_sessions(anon: TestClient) -> None:  # noqa: F811
    other_device = _signup(anon)["access_token"]
    here = _login(anon).json()["access_token"]

    r = anon.post("/api/auth/password", json={"current_password": "Not-The-One-1", "new_password": "Brand-New-Teal-7"}, headers=_auth(here))
    assert r.status_code == 422 and "current password" in r.json()["detail"]
    r = anon.post("/api/auth/password", json={"new_password": "Brand-New-Teal-7"}, headers=_auth(here))
    assert r.status_code == 422  # the current password is required once one exists

    r = anon.post("/api/auth/password", json={"current_password": PW, "new_password": "Brand-New-Teal-7"}, headers=_auth(here))
    assert r.status_code == 200, r.text
    assert anon.get("/api/auth/me", headers=_auth(other_device)).status_code == 401
    assert anon.get("/api/auth/me", headers=_auth(here)).status_code == 401  # the old token here too…
    assert anon.get("/api/auth/me", headers=_auth(r.json()["access_token"])).status_code == 200  # …replaced by this one
    assert _login(anon).status_code == 401
    assert _login(anon, password="Brand-New-Teal-7").status_code == 200


def test_forgotten_password_reset_by_email_code(anon: TestClient) -> None:  # noqa: F811
    old_session = _signup(anon)["access_token"]
    r = anon.post("/api/auth/password/request-reset", json={"identifier": "DIU-2041"})
    assert r.status_code == 200 and r.json()["purpose"] == "pw_reset"
    ch, code = r.json()["challenge_id"], anon.outbox[-1]["code"]  # type: ignore[attr-defined]
    assert anon.outbox[-1]["purpose"] == "pw_reset"  # type: ignore[attr-defined]

    # A reset code never signs in by itself, and a weak password does not use the code up.
    assert anon.post("/api/auth/verify-otp", json={"challenge_id": ch, "code": code}).status_code == 400
    weak = anon.post("/api/auth/password/reset", json={"challenge_id": ch, "code": code, "new_password": "short"})
    assert weak.status_code == 422
    wrong = anon.post("/api/auth/password/reset", json={"challenge_id": ch, "code": "000000" if code != "000000" else "111111", "new_password": "Reset-Teal-Lamp-9"})
    assert wrong.status_code == 400

    r = anon.post("/api/auth/password/reset", json={"challenge_id": ch, "code": code, "new_password": "Reset-Teal-Lamp-9"})
    assert r.status_code == 200, r.text
    assert anon.get("/api/auth/me", headers=_auth(old_session)).status_code == 401
    assert _login(anon, password="Reset-Teal-Lamp-9").status_code == 200
    assert anon.post("/api/auth/password/reset", json={"challenge_id": ch, "code": code, "new_password": "Another-Teal-8"}).status_code == 400  # used up


def test_one_network_cannot_try_endless_passwords(anon: TestClient, monkeypatch: pytest.MonkeyPatch) -> None:  # noqa: F811
    from app.core import ratelimit
    from app.core.config import get_settings

    monkeypatch.setattr(get_settings(), "app_env", "production")
    monkeypatch.setattr(get_settings(), "login_attempts_per_address_hour", 3)
    ratelimit._requests.clear()
    try:
        codes = [_login(anon, identifier=f"user{i}@example.org").status_code for i in range(5)]
    finally:
        ratelimit._requests.clear()
    assert codes == [401, 401, 401, 429, 429]
