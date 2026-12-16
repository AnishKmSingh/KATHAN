"""Deleting, restoring and permanently erasing cases."""

from datetime import timedelta
from pathlib import Path

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import select, update

SAMPLE = Path(__file__).resolve().parents[2] / "sample_data"


@pytest.fixture()
def outbox(client: TestClient, monkeypatch: pytest.MonkeyPatch) -> list[dict]:
    from app.core.config import get_settings
    from app.services import mailer

    sent: list[dict] = []

    def fake_send(to: str, name: str, code: str, purpose: str, case_number: str | None = None) -> str:
        sent.append({"to": to, "code": code, "purpose": purpose, "case_number": case_number})
        return "email"

    monkeypatch.setattr(mailer, "send_otp", fake_send)
    monkeypatch.setattr(get_settings(), "otp_resend_seconds", 0)
    return sent


def _session():  # noqa: ANN202
    from app.db.session import get_sessionmaker

    return get_sessionmaker()()


def _case(client: TestClient, number: str = "DEL-001", closed: bool = True) -> str:
    r = client.post("/api/cases", json={"case_number": number, "title": "Finished case", "category": "Theft"})
    assert r.status_code == 201, r.text
    case_id = r.json()["id"]
    assert r.json()["my_role"] == "owner"
    if closed:
        assert client.post(f"/api/cases/{case_id}/status", json={"status": "solved", "confirm_solved": True}).status_code == 200
    return case_id


def _other_investigator() -> TestClient:
    from app.core.security import create_access_token
    from app.main import app
    from app.models import User

    with _session() as db:
        user = User(email="other@test.local", full_name="Other Investigator", badge_id="TEST-002", role="Investigator")
        db.add(user)
        db.commit()
        token, _ = create_access_token(user.id)
    c = TestClient(app)
    c.headers["Authorization"] = f"Bearer {token}"
    return c


def _request(client: TestClient, case_id: str, number: str = "DEL-001", action: str = "delete") -> str:
    r = client.post(f"/api/cases/{case_id}/{action}/request-otp", json={"case_number": number})
    assert r.status_code == 200, r.text
    return r.json()["challenge_id"]


def _delete(client: TestClient, outbox: list[dict], case_id: str, number: str = "DEL-001") -> None:
    ch = _request(client, case_id, number)
    r = client.post(f"/api/cases/{case_id}/delete", json={"challenge_id": ch, "code": outbox[-1]["code"], "reason": "completed"})
    assert r.status_code == 200, r.text


def _age(case_id: str, days: int) -> None:
    from app.db.base import utcnow
    from app.models import Case

    with _session() as db:
        db.execute(update(Case).where(Case.id == case_id).values(deleted_at=utcnow() - timedelta(days=days)))
        db.commit()


def _wrong(code: str) -> str:
    return "111111" if code != "111111" else "222222"


def test_only_a_solved_case_can_be_deleted_and_the_id_must_match(client: TestClient, outbox: list[dict]) -> None:
    case_id = _case(client, closed=False)
    url = f"/api/cases/{case_id}/delete/request-otp"
    assert client.post(url, json={"case_number": "DEL-001"}).status_code == 409
    client.post(f"/api/cases/{case_id}/status", json={"status": "solved", "confirm_solved": True})
    assert client.post(url, json={"case_number": "DEL-002"}).status_code == 422
    assert outbox == []
    assert client.post(url, json={"case_number": " del-001 "}).status_code == 200
    assert outbox[0] | {"code": ""} == {"to": "officer@test.local", "code": "", "purpose": "case_del", "case_number": "DEL-001"}

    # Reopened after the code was sent: the code no longer helps.
    ch = _request(client, case_id)
    client.post(f"/api/cases/{case_id}/status", json={"status": "active"})
    body = {"challenge_id": ch, "code": outbox[-1]["code"], "reason": "completed"}
    assert client.post(f"/api/cases/{case_id}/delete", json=body).status_code == 409


def test_wrong_expired_reused_and_mismatched_codes(client: TestClient, outbox: list[dict]) -> None:
    from app.db.base import utcnow
    from app.models import OtpChallenge

    a, b = _case(client, "DEL-001"), _case(client, "DEL-002")
    ch = _request(client, a)
    code = outbox[-1]["code"]
    body = {"challenge_id": ch, "code": code, "reason": "completed"}

    assert "4 attempts left" in client.post(f"/api/cases/{a}/delete", json=body | {"code": _wrong(code)}).json()["detail"]
    assert client.post(f"/api/cases/{a}/delete", json=body | {"reason": "other"}).status_code == 422  # needs a note
    assert client.post(f"/api/cases/{b}/delete", json=body).status_code == 400  # code belongs to another case
    assert client.post("/api/auth/verify-otp", json={"challenge_id": ch, "code": code}).status_code == 400  # not a sign-in code

    with _session() as db:
        db.execute(update(OtpChallenge).where(OtpChallenge.id == ch).values(expires_at=utcnow() - timedelta(seconds=1)))
        db.commit()
    assert client.post(f"/api/cases/{a}/delete", json=body).status_code == 400
    assert {c["id"] for c in client.get("/api/cases").json()} == {a, b}  # nothing was deleted

    ch = _request(client, a)
    for _ in range(5):
        client.post(f"/api/cases/{a}/delete", json=body | {"challenge_id": ch, "code": _wrong(outbox[-1]["code"])})
    assert client.post(f"/api/cases/{a}/delete", json=body | {"challenge_id": ch, "code": outbox[-1]["code"]}).status_code == 400

    # A sign-in code cannot confirm a deletion.
    login = client.post("/api/auth/login/request-otp", json={"identifier": "TEST-001"}).json()["challenge_id"]
    assert client.post(f"/api/cases/{a}/delete", json=body | {"challenge_id": login, "code": outbox[-1]["code"]}).status_code == 400


def test_only_the_owner_and_never_the_demo_case(client: TestClient, outbox: list[dict]) -> None:
    from app.models import Case

    case_id = _case(client)
    other = _other_investigator()
    code_url, restore_url = f"/api/cases/{case_id}/delete/request-otp", f"/api/cases/{case_id}/restore"
    assert other.post(code_url, json={"case_number": "DEL-001"}).status_code == 404  # not a member: knows nothing
    assert client.post(f"/api/cases/{case_id}/members", json={"identifier": "TEST-002", "role": "editor"}).status_code == 201
    assert other.post(code_url, json={"case_number": "DEL-001"}).status_code == 403
    ch = _request(client, case_id)
    body = {"challenge_id": ch, "code": outbox[-1]["code"], "reason": "completed"}
    assert other.post(f"/api/cases/{case_id}/delete", json=body).status_code == 403

    _delete(client, outbox, case_id)
    assert other.get("/api/cases/deleted").json() == []
    assert other.post(restore_url).status_code == 403

    demo = _case(client, "DEMO-1")
    with _session() as db:
        db.execute(update(Case).where(Case.id == demo).values(is_synthetic=True))
        db.commit()
    assert client.post(f"/api/cases/{demo}/delete/request-otp", json={"case_number": "DEMO-1"}).status_code == 403


def test_deleted_case_is_hidden_everywhere_then_restored(client: TestClient, outbox: list[dict]) -> None:
    case_id = _case(client)
    person = client.post(f"/api/cases/{case_id}/persons", json={"name": "Arjun", "role": "subject"}).json()["id"]
    st = client.post(f"/api/cases/{case_id}/statements", data={"title": "S", "text": "I reached home at approximately 11:00 PM."}).json()["id"]
    claim = client.post(f"/api/statements/{st}/extract-claims").json()["claims"][0]["id"]
    with (SAMPLE / "calls/arjun_cdr.csv").open("rb") as fh:
        ev = client.post(f"/api/cases/{case_id}/evidence", data={"category": "call"}, files={"file": ("cdr.csv", fh, "text/csv")}).json()["id"]
    record = client.get(f"/api/evidence/{ev}/records").json()["items"][0]["id"]
    assert client.post(f"/api/cases/{case_id}/analysis/run", json={}).status_code in (200, 201)
    finding = client.get("/api/findings").json()[0]["id"]
    report = client.post(f"/api/cases/{case_id}/reports").json()["id"]
    single = [
        f"/api/cases/{case_id}", f"/api/cases/{case_id}/statements", f"/api/cases/{case_id}/timeline", f"/api/statements/{st}",
        f"/api/evidence/{ev}", f"/api/evidence/{ev}/file", f"/api/evidence/{ev}/records", f"/api/records/{record}",
        f"/api/findings/{finding}", f"/api/reports/{report}/download",
    ]
    lists = ["/api/cases", "/api/evidence", "/api/findings", "/api/reports"]
    assert [client.get(u).status_code for u in single] == [200] * len(single)
    assert all(client.get(u).json() for u in lists)

    _delete(client, outbox, case_id)

    assert [client.get(u).status_code for u in single] == [404] * len(single)
    assert client.patch(f"/api/persons/{person}", json={"name": "X"}).status_code == 404
    assert client.patch(f"/api/claims/{claim}", json={}).status_code == 404
    assert [client.get(u).json() for u in lists] == [[], [], [], []]
    d = client.get("/api/dashboard").json()
    assert d["recent_cases"] == []
    assert not any(d["metrics"].values())
    # The Case ID stays reserved, and the message says why.
    r = client.post("/api/cases", json={"case_number": "DEL-001", "title": "Again", "category": "Theft"})
    assert r.status_code == 409 and "Deleted cases" in r.json()["detail"]

    (row,) = client.get("/api/cases/deleted").json()
    assert (row["deletion_reason"], row["stats"]["evidence_items"], row["stats"]["reports"]) == ("completed", 1, 1)
    assert client.post(f"/api/cases/{case_id}/restore").status_code == 200
    assert [client.get(u).status_code for u in single] == [200] * len(single)
    assert client.get("/api/cases/deleted").json() == []


def test_permanent_deletion_waits_removes_files_and_keeps_the_audit_trail(client: TestClient, outbox: list[dict]) -> None:
    from app.core.config import get_settings
    from app.models import AuditLog, Case, EvidenceItem

    case_id, kept = _case(client), _case(client, "KEEP-1")
    for cid in (case_id, kept):
        with (SAMPLE / "calls/arjun_cdr.csv").open("rb") as fh:
            client.post(f"/api/cases/{cid}/evidence", data={"category": "call"}, files={"file": ("cdr.csv", fh, "text/csv")})
    folder = get_settings().storage_dir / "cases"
    erase = f"/api/cases/{case_id}/erase"
    assert client.post(f"{erase}/request-otp", json={"case_number": "DEL-001"}).status_code == 409  # not deleted yet
    _delete(client, outbox, case_id)
    assert client.post(f"{erase}/request-otp", json={"case_number": "DEL-001"}).status_code == 409  # still inside 30 days
    _age(case_id, 29)
    assert client.post(f"{erase}/request-otp", json={"case_number": "DEL-001"}).status_code == 409
    _age(case_id, 31)
    ch = _request(client, case_id, action="erase")
    assert outbox[-1]["purpose"] == "case_wipe"
    code = outbox[-1]["code"]
    assert client.post(erase, json={"challenge_id": ch, "code": _wrong(code)}).status_code == 400
    assert (folder / case_id).exists()
    assert client.post(erase, json={"challenge_id": ch, "code": code}).status_code == 200

    assert not (folder / case_id).exists() and (folder / kept).exists()
    with _session() as db:
        assert db.get(Case, case_id) is None
        assert [e.case_id for e in db.scalars(select(EvidenceItem))] == [kept]
        assert {e.case_number for e in db.scalars(select(AuditLog).where(AuditLog.case_id == case_id))} == {"DEL-001"}
    items = client.get("/api/audit", params={"case_id": case_id}).json()["items"]
    assert [i["action"] for i in items] == ["case.erased", "case.deleted", "evidence.uploaded", "case.status_changed", "case.created"]
    assert items[0]["actor_name"] == "Test Investigator" and items[0]["case_number"] == "DEL-001"
    assert items[0]["details"]["reason"] == "completed"
    assert _case(client, "DEL-001")  # the Case ID is free again


def test_storage_refuses_paths_outside_one_case(db_ready: None) -> None:
    from app.services import storage

    for bad in ("", ".", "..", "../cases", "a/b"):
        with pytest.raises(ValueError):
            storage.delete_case_files(bad)
