"""Closing a case: archive and restore, holds, and permanent deletion with its password check and final confirmation."""

from datetime import timedelta
from pathlib import Path

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import inspect, select, text, update

SAMPLE = Path(__file__).resolve().parents[2] / "sample_data"
PW = "Teal-Lantern-42"
WARNING = "Permanently deleting this case may remove its associated investigation records. This action cannot be undone."


def _session():  # noqa: ANN202
    from app.db.session import get_sessionmaker

    return get_sessionmaker()()


def _set_password(badge: str = "TEST-001") -> None:
    from app.core.security import hash_password
    from app.models import User

    with _session() as db:
        db.execute(update(User).where(User.badge_id == badge).values(password_hash=hash_password(PW)))
        db.commit()


@pytest.fixture()
def owner(client: TestClient) -> TestClient:
    _set_password()
    return client


def _other(badge: str = "TEST-002") -> TestClient:
    from app.core.security import create_access_token, hash_password
    from app.main import app
    from app.models import User

    with _session() as db:
        user = User(
            email=f"{badge.lower()}@test.local", full_name=f"Investigator {badge}", badge_id=badge, role="Investigator",
            password_hash=hash_password(PW),
        )
        db.add(user)
        db.commit()
        token, _ = create_access_token(user.id)
    c = TestClient(app)
    c.headers["Authorization"] = f"Bearer {token}"
    return c


def _set(case_id: str, **values: object) -> None:
    from app.models import Case

    with _session() as db:
        db.execute(update(Case).where(Case.id == case_id).values(**values))
        db.commit()


def _case(c: TestClient, number: str = "DEL-001", status: str = "solved", solved_days_ago: int | None = 31) -> str:
    from app.db.base import utcnow

    r = c.post("/api/cases", json={"case_number": number, "title": "Finished case", "category": "Theft"})
    assert r.status_code == 201, r.text
    case_id = r.json()["id"]
    if status == "under_review":
        assert c.post(f"/api/cases/{case_id}/status", json={"status": status}).status_code == 200
    if status in ("solved", "archived"):
        assert c.post(f"/api/cases/{case_id}/status", json={"status": "solved", "confirm_solved": True}).status_code == 200
    if status == "archived":
        assert _archive(c, case_id).status_code == 200
    if status in ("solved", "archived") and solved_days_ago:
        _set(case_id, solved_at=utcnow() - timedelta(days=solved_days_ago))
    return case_id


def _archive(c: TestClient, case_id: str):  # noqa: ANN202
    return c.post(f"/api/cases/{case_id}/archive", json={"confirm": True})


def _verify(c: TestClient, case_id: str, password: str = PW):  # noqa: ANN202
    return c.post(f"/api/cases/{case_id}/deletion/verify", json={"password": password})


def _confirm(c: TestClient, case_id: str, token: str, number: str = "DEL-001", confirm: bool = True):  # noqa: ANN202
    body = {"verification_token": token, "case_number": number, "confirm": confirm}
    return c.post(f"/api/cases/{case_id}/deletion/confirm", json=body)


def _actions(c: TestClient, case_id: str) -> list[str]:
    return [e["action"] for e in _audit(c, case_id)]


def _audit(c: TestClient, case_id: str) -> list[dict]:
    """Newest first."""
    return c.get("/api/audit", params={"case_id": case_id, "limit": 200}).json()["items"]


def _exists(case_id: str) -> bool:
    from app.models import Case

    with _session() as db:
        return db.get(Case, case_id) is not None


def _upload(c: TestClient, case_id: str, category: str, path: str) -> str:
    with (SAMPLE / path).open("rb") as fh:
        r = c.post(f"/api/cases/{case_id}/evidence", data={"category": category}, files={"file": (Path(path).name, fh, "text/csv")})
    assert r.status_code == 201, r.text
    return r.json()["id"]


def _fill(c: TestClient, case_id: str) -> dict[str, str]:
    person = c.post(f"/api/cases/{case_id}/persons", json={"name": "Arjun", "role": "subject"}).json()["id"]
    st = c.post(
        f"/api/cases/{case_id}/statements", data={"title": "S", "person_id": person},
        files={"file": ("s.txt", b"I reached home at approximately 11:00 PM on 14 March 2026.", "text/plain")},
    ).json()["id"]
    c.post(f"/api/statements/{st}/extract-claims")
    ev = _upload(c, case_id, "call", "calls/arjun_cdr.csv")
    _upload(c, case_id, "gps", "gps/arjun_device_locations.csv")
    run = c.post(f"/api/cases/{case_id}/analysis/run", json={})
    assert run.status_code == 200, run.text
    report = c.post(f"/api/cases/{case_id}/reports").json()["id"]
    return {"person": person, "statement": st, "evidence": ev, "finding": run.json()["findings"][0]["id"], "report": report}


# ---- archive and restore ----------------------------------------------------


@pytest.mark.parametrize("status", ["active", "under_review"])
def test_only_a_solved_case_can_be_archived(owner: TestClient, status: str) -> None:
    case_id = _case(owner, status=status)
    r = _archive(owner, case_id)
    assert r.status_code == 409 and "solved" in r.json()["detail"]


def test_archiving_needs_confirmation_and_keeps_everything(owner: TestClient) -> None:
    case_id = _case(owner, status="active")
    ids = _fill(owner, case_id)
    owner.post(f"/api/cases/{case_id}/status", json={"status": "solved", "confirm_solved": True})
    pages = [f"/api/cases/{case_id}{p}" for p in ("/statements", "/claims", "/evidence", "/analysis", "/analysis/runs", "/network", "/reports")]
    timeline = f"/api/cases/{case_id}/timeline"
    single = [f"/api/statements/{ids['statement']}", f"/api/evidence/{ids['evidence']}", f"/api/findings/{ids['finding']}"]
    before = {u: owner.get(u).json() for u in (*pages, timeline, *single)}
    solved_at = owner.get(f"/api/cases/{case_id}").json()["solved_at"]

    assert owner.post(f"/api/cases/{case_id}/archive", json={}).status_code == 422
    assert owner.get(f"/api/cases/{case_id}").json()["status"] == "solved"
    r = _archive(owner, case_id)
    assert r.status_code == 200 and r.json()["status"] == "archived" and r.json()["solved_at"] == solved_at
    assert _archive(owner, case_id).status_code == 409

    assert owner.get("/api/cases").json() == []
    assert [c["id"] for c in owner.get("/api/cases", params={"status": "archived"}).json()] == [case_id]
    assert {u: owner.get(u).json() for u in before} == before
    assert owner.get(f"/api/reports/{ids['report']}/download").status_code == 200
    assert owner.get(f"/api/evidence/{ids['evidence']}/file").status_code == 200
    d = owner.get("/api/dashboard").json()
    assert d["case_status"] == {"active": 0, "under_review": 0, "solved": 0, "archived": 1}
    assert d["open_cases"] == [] and d["recent_cases"] == [] and d["metrics"]["total_cases"] == 1
    r = owner.post("/api/cases", json={"case_number": "DEL-001", "title": "Again", "category": "Theft"})
    assert r.status_code == 409 and "Archived cases" in r.json()["detail"]


def test_an_archived_case_is_read_only_until_it_is_restored(owner: TestClient) -> None:
    case_id = _case(owner, status="active")
    ids = _fill(owner, case_id)
    owner.post(f"/api/cases/{case_id}/status", json={"status": "solved", "confirm_solved": True})
    _archive(owner, case_id)
    for r in (
        owner.patch(f"/api/cases/{case_id}", json={"title": "Changed"}),
        owner.post(f"/api/cases/{case_id}/status", json={"status": "active"}),
        owner.post(f"/api/cases/{case_id}/urgent", json={"is_urgent": True}),
        owner.patch(f"/api/statements/{ids['statement']}", json={"title": "Changed"}),
        owner.post(f"/api/findings/{ids['finding']}/review", json={"action": "reviewed"}),
        owner.delete(f"/api/persons/{ids['person']}"),
        owner.post(f"/api/cases/{case_id}/analysis/run", json={}),
        owner.post(f"/api/cases/{case_id}/case-number", json={"case_number": "NEW-1", "password": PW}),
    ):
        assert r.status_code == 409 and "archived" in r.json()["detail"], r.text

    r = owner.post(f"/api/cases/{case_id}/restore")
    assert r.status_code == 200 and r.json()["status"] == "solved"
    assert [c["id"] for c in owner.get("/api/cases").json()] == [case_id]
    assert owner.patch(f"/api/cases/{case_id}", json={"title": "Changed"}).status_code == 200
    assert owner.post(f"/api/cases/{case_id}/restore").status_code == 409
    assert {"case.archived", "case.restored"} <= set(_actions(owner, case_id))


def test_only_authorised_investigators_restore(owner: TestClient) -> None:
    case_id = _case(owner, status="archived")
    viewer, editor, stranger = _other("VIEW-1"), _other("EDIT-1"), _other("OUT-1")
    for badge, role in (("VIEW-1", "viewer"), ("EDIT-1", "editor")):
        assert owner.post(f"/api/cases/{case_id}/members", json={"identifier": badge, "role": role}).status_code == 201
    assert stranger.post(f"/api/cases/{case_id}/restore").status_code == 404
    assert viewer.post(f"/api/cases/{case_id}/restore").status_code == 403
    assert viewer.get(f"/api/cases/{case_id}").json()["status"] == "archived"
    assert editor.post(f"/api/cases/{case_id}/restore").status_code == 200


# ---- when permanent deletion is refused -------------------------------------


@pytest.mark.parametrize("status", ["active", "under_review"])
def test_an_open_case_cannot_be_permanently_deleted(owner: TestClient, status: str) -> None:
    case_id = _case(owner, status=status)
    check = owner.get(f"/api/cases/{case_id}/deletion").json()
    assert check["can_delete"] is False and "solved or archived" in check["reasons"][0]
    assert _verify(owner, case_id).status_code == 409
    assert _confirm(owner, case_id, "x").status_code == 409
    assert _exists(case_id)
    assert _audit(owner, case_id)[0]["details"]["result"] == "rejected"


def test_without_the_deletion_permission(owner: TestClient) -> None:
    case_id = _case(owner, status="archived")
    editor, stranger = _other("EDIT-1"), _other("OUT-1")
    owner.post(f"/api/cases/{case_id}/members", json={"identifier": "EDIT-1", "role": "editor"})
    token = _verify(owner, case_id).json()["verification_token"]
    assert _verify(stranger, case_id).status_code == 404
    assert _verify(editor, case_id).status_code == 403
    assert _confirm(editor, case_id, token).status_code == 403  # not even with the owner's token
    assert editor.get(f"/api/cases/{case_id}/deletion").status_code == 403
    from app.main import app

    assert _verify(TestClient(app), case_id).status_code == 401
    assert _exists(case_id)
    entry = _audit(owner, case_id)[0]
    assert (entry["action"], entry["actor_name"]) == ("case.deletion_rejected", "Investigator EDIT-1")


def test_the_retention_period_blocks_deletion_and_is_explained(owner: TestClient) -> None:
    case_id = _case(owner, status="archived", solved_days_ago=29)
    check = owner.get(f"/api/cases/{case_id}/deletion").json()
    assert check["can_delete"] is False and check["retention_days"] == 30
    assert "Retention policy" in check["reasons"][0] and "keep it archived" in check["reasons"][0]
    r = _verify(owner, case_id)
    assert r.status_code == 409 and "Retention policy" in r.json()["detail"]
    assert owner.get(f"/api/cases/{case_id}").json()["status"] == "archived"
    # Restoring and archiving again neither restarts nor shortens the period.
    owner.post(f"/api/cases/{case_id}/restore")
    _archive(owner, case_id)
    assert owner.get(f"/api/cases/{case_id}/deletion").json()["deletable_from"] == check["deletable_from"]


@pytest.mark.parametrize("kind", ["legal", "investigation"])
def test_a_hold_blocks_deletion_until_the_owner_releases_it(owner: TestClient, kind: str) -> None:
    case_id = _case(owner, status="archived")
    editor = _other("EDIT-1")
    owner.post(f"/api/cases/{case_id}/members", json={"identifier": "EDIT-1", "role": "editor"})
    token = _verify(owner, case_id).json()["verification_token"]
    hold, release = f"/api/cases/{case_id}/hold", f"/api/cases/{case_id}/hold/release"
    assert editor.post(hold, json={"type": kind, "reason": "  "}).status_code == 422
    r = editor.post(hold, json={"type": kind, "reason": "Court order 12/2026"})
    assert r.status_code == 200 and r.json()["hold_placed_by_name"] == "Investigator EDIT-1"
    assert owner.post(hold, json={"type": kind, "reason": "Another"}).status_code == 409

    # Placed after the password check: the final step still refuses.
    r = _confirm(owner, case_id, token)
    assert r.status_code == 409 and "Court order 12/2026" in r.json()["detail"]
    assert _verify(owner, case_id).status_code == 409
    assert _exists(case_id)

    assert editor.post(release, json={"password": PW}).status_code == 403
    assert owner.post(release, json={"password": "wrong"}).status_code == 403
    assert owner.get(f"/api/cases/{case_id}").json()["hold_type"] == kind
    assert owner.post(release, json={"password": PW}).json()["hold_type"] is None
    assert owner.get(f"/api/cases/{case_id}/deletion").json()["can_delete"] is True
    assert {"case.hold_placed", "case.hold_released"} <= set(_actions(owner, case_id))


def test_the_demo_case_is_never_archived_or_deleted(owner: TestClient) -> None:
    case_id = _case(owner)
    _set(case_id, is_synthetic=True)
    assert _archive(owner, case_id).status_code == 409
    assert _verify(owner, case_id).status_code == 409


# ---- identity check and final confirmation ----------------------------------


def test_a_wrong_password_prevents_deletion_and_is_never_stored(owner: TestClient, caplog: pytest.LogCaptureFixture) -> None:
    case_id = _case(owner, status="archived")
    r = _verify(owner, case_id, "Wrong-Guess-99")
    assert r.status_code == 403 and "verification_token" not in r.json()
    assert _actions(owner, case_id)[:2] == ["case.identity_failed", "case.deletion_requested"]
    for _ in range(3):
        assert _verify(owner, case_id, "Wrong-Guess-99").status_code == 403
    assert _verify(owner, case_id, "Wrong-Guess-99").status_code == 429  # the fifth pauses password checks
    assert _verify(owner, case_id).status_code == 429  # even the right one
    assert _exists(case_id)
    with _session() as db:
        for table in inspect(db.get_bind()).get_table_names():
            dump = str(db.execute(text(f'SELECT * FROM "{table}"')).all())
            assert "Wrong-Guess-99" not in dump and PW not in dump, table
    assert "Wrong-Guess-99" not in caplog.text and PW not in caplog.text


def test_an_account_without_a_password_cannot_delete(client: TestClient) -> None:
    case_id = _case(client, status="archived")
    assert client.get(f"/api/cases/{case_id}/deletion").json()["has_password"] is False
    for guess in ("", "!", PW):
        assert _verify(client, case_id, guess).status_code == 403
    assert _exists(case_id)


def test_the_password_alone_deletes_nothing_and_shows_what_is_affected(owner: TestClient) -> None:
    case_id = _case(owner, status="active")
    _fill(owner, case_id)
    owner.post(f"/api/cases/{case_id}/status", json={"status": "solved", "confirm_solved": True})
    from app.db.base import utcnow

    _set(case_id, solved_at=utcnow() - timedelta(days=31))
    r = _verify(owner, case_id)
    assert r.status_code == 200, r.text
    body = r.json()
    assert (body["case_number"], body["title"], body["status"]) == ("DEL-001", "Finished case", "solved")
    assert (body["statements"], body["evidence_items"], body["warning"]) == (1, 2, WARNING)
    counts = {a["label"]: a["count"] for a in body["affected"]}
    assert counts["Statements"] == 1 and counts["GPS records"] > 0 and counts["Call records"] > 0 and counts["Generated reports"] == 1
    assert {"Wi-Fi logs", "CCTV metadata", "Findings", "Analysis runs", "Timeline", "Evidence Map"} <= set(counts)
    assert _exists(case_id) and owner.get(f"/api/cases/{case_id}").json()["stats"]["evidence_items"] == 2
    assert "case.erased" not in _actions(owner, case_id)


def test_the_final_confirmation_is_required(owner: TestClient) -> None:
    from app.core.security import create_access_token, create_deletion_token

    case_id, second = _case(owner, status="archived"), _case(owner, "DEL-002", status="archived")
    token = _verify(owner, case_id).json()["verification_token"]
    assert _confirm(owner, case_id, token, confirm=False).status_code == 422
    assert _confirm(owner, case_id, token, number="DEL-002").status_code == 422
    assert _confirm(owner, case_id, "x").status_code == 403
    assert _confirm(owner, second, token, number="DEL-002").status_code == 403  # checked for the other case

    me = owner.get("/api/auth/me").json()["id"]
    session_token = owner.headers["Authorization"].split()[1]
    assert _confirm(owner, case_id, session_token).status_code == 403  # a sign-in token proves no password
    assert _confirm(owner, case_id, create_deletion_token(me, case_id, "another-session", 0)[0]).status_code == 403
    # and the other way round: the confirmation does not sign anyone in
    from app.main import app

    assert TestClient(app).get("/api/auth/me", headers={"Authorization": f"Bearer {token}"}).status_code == 401
    other_session = TestClient(app)
    other_session.headers["Authorization"] = f"Bearer {create_access_token(me)[0]}"
    assert _confirm(other_session, case_id, token).status_code == 403
    assert _exists(case_id) and _exists(second)
    assert _confirm(owner, case_id, token, number=" del-001 ").status_code == 200
    assert not _exists(case_id) and _exists(second)


def test_the_confirmation_expires(owner: TestClient, monkeypatch: pytest.MonkeyPatch) -> None:
    from app.core.config import get_settings

    case_id = _case(owner, status="archived")
    monkeypatch.setattr(get_settings(), "deletion_confirm_minutes", -1)
    token = _verify(owner, case_id).json()["verification_token"]
    r = _confirm(owner, case_id, token)
    assert r.status_code == 403 and "expired" in r.json()["detail"]
    assert _exists(case_id)


def test_a_reopened_case_is_safe_although_the_password_was_checked(owner: TestClient) -> None:
    case_id = _case(owner)
    token = _verify(owner, case_id).json()["verification_token"]
    owner.post(f"/api/cases/{case_id}/status", json={"status": "active"})
    assert _confirm(owner, case_id, token).status_code == 409
    assert _exists(case_id)


# ---- what is deleted and what is kept ---------------------------------------


def test_deletion_removes_every_record_and_file_of_this_case_only(owner: TestClient) -> None:
    from app.core.config import get_settings
    from app.db.base import Base
    from app.db.base import utcnow
    from app.models import AuditLog

    case_id, kept = _case(owner, status="active"), _case(owner, "KEEP-1", status="active")
    for cid in (case_id, kept):
        _fill(owner, cid)
    tables = {t.name: t for t in Base.metadata.sorted_tables if t.name != "users"}

    def rows() -> dict[str, int]:
        with _session() as db:
            return {n: len(db.execute(select(t)).all()) for n, t in tables.items() if n not in ("audit_logs", "otp_challenges", "revoked_sessions")}

    before = rows()
    owner.post(f"/api/cases/{case_id}/status", json={"status": "solved", "confirm_solved": True})
    _archive(owner, case_id)
    _set(case_id, solved_at=utcnow() - timedelta(days=31))
    folder = get_settings().storage_dir / "cases"
    kept_files = sorted(p.name for p in (folder / kept).rglob("*"))
    assert (folder / case_id).exists()
    token = _verify(owner, case_id).json()["verification_token"]
    assert _confirm(owner, case_id, token).status_code == 200

    # Both cases were filled the same way, so exactly half of every table is left: nothing orphaned, nothing extra gone.
    assert rows() == {n: c // 2 for n, c in before.items()}
    with _session() as db:
        for name, table in tables.items():
            if "case_id" in table.c and name != "audit_logs":
                assert set(db.scalars(select(table.c.case_id))) <= {kept}, name
        assert {e.case_number for e in db.scalars(select(AuditLog).where(AuditLog.case_id == case_id))} == {"DEL-001"}
    assert not (folder / case_id).exists()
    assert sorted(p.name for p in (folder / kept).rglob("*")) == kept_files
    assert owner.get(f"/api/cases/{kept}/analysis").status_code == 200

    log = _audit(owner, case_id)
    assert [e["action"] for e in log][:6] == [
        "case.erased", "case.identity_verified", "case.deletion_requested", "case.archived", "case.status_changed", "report.generated",
    ]
    assert log[-1]["action"] == "case.created"
    assert log[0]["actor_name"] == "Test Investigator" and log[0]["case_number"] == "DEL-001" and log[0]["created_at"]
    assert log[0]["details"]["result"] == "deleted" and log[0]["details"]["contents"]["Evidence files"] == 2
    assert _case(owner, "DEL-001")  # the Case ID is free again


def test_if_the_database_step_fails_nothing_is_lost(owner: TestClient, monkeypatch: pytest.MonkeyPatch) -> None:
    from sqlalchemy.orm import Session

    from app.core.config import get_settings

    case_id = _case(owner, status="active")
    _fill(owner, case_id)
    _set(case_id, status="archived", solved_at=None, status_changed_at=None, updated_at=text("now() - interval '31 days'"))
    token = _verify(owner, case_id).json()["verification_token"]

    def broken(self, obj) -> None:  # noqa: ANN001, ARG001
        raise RuntimeError("database failure")

    with monkeypatch.context() as m:
        m.setattr(Session, "delete", broken)
        with pytest.raises(RuntimeError):
            _confirm(owner, case_id, token)
    assert _exists(case_id) and any((get_settings().storage_dir / "cases" / case_id).rglob("*.csv"))
    assert "case.erased" not in _actions(owner, case_id)


def test_files_that_cannot_be_removed_are_reported(owner: TestClient, monkeypatch: pytest.MonkeyPatch) -> None:
    from app.services import storage

    def locked(case_id: str) -> None:
        raise PermissionError(case_id)

    case_id = _case(owner, status="archived")
    token = _verify(owner, case_id).json()["verification_token"]
    monkeypatch.setattr(storage, "delete_case_files", locked)
    r = _confirm(owner, case_id, token)
    assert r.status_code == 200 and "could not be removed" in r.json()["message"]
    assert _audit(owner, case_id)[0]["action"] == "case.files_left"


def test_storage_refuses_paths_outside_one_case(db_ready: None) -> None:
    from app.services import storage

    for bad in ("", ".", "..", "../cases", "a/b"):
        with pytest.raises(ValueError):
            storage.delete_case_files(bad)


# ---- created by mistake ------------------------------------------------------


def _mistake(c: TestClient, case_id: str, password: str = PW, note: str = "Only a test case"):  # noqa: ANN202
    return c.post(f"/api/cases/{case_id}/deletion/verify", json={"password": password, "mistake_note": note})


@pytest.mark.parametrize("status", ["active", "under_review", "solved", "archived"])
def test_a_case_created_by_mistake_can_go_at_once(owner: TestClient, status: str) -> None:
    case_id = _case(owner, status=status, solved_days_ago=None)
    _set(case_id, title="Test")
    check = owner.get(f"/api/cases/{case_id}/deletion").json()
    assert check["can_delete"] is False and check["mistake_reasons"] == []
    assert _verify(owner, case_id).status_code == 409  # the ordinary route still refuses
    assert _mistake(owner, case_id, note=" x ").status_code == 422
    assert _mistake(owner, case_id, password="wrong").status_code == 403
    token = _mistake(owner, case_id).json()["verification_token"]
    assert _exists(case_id)
    assert _confirm(owner, case_id, token, confirm=False).status_code == 422
    assert _confirm(owner, case_id, token).status_code == 200
    assert not _exists(case_id)
    entry = _audit(owner, case_id)[0]
    assert entry["action"] == "case.erased" and entry["details"]["created_by_mistake"] == "Only a test case"


def test_an_owner_assigned_by_the_server_is_not_sharing(owner: TestClient) -> None:
    from app.models import Case, CaseMember
    from app.services import access

    case_id = _case(owner, status="active")
    with _session() as db:
        db.query(CaseMember).filter_by(case_id=case_id).delete()
        access.assign_owner(db, db.get(Case, case_id), "TEST-001")
    assert owner.get(f"/api/cases/{case_id}/deletion").json()["mistake_reasons"] == []


def test_a_case_in_real_use_is_not_a_mistake(owner: TestClient) -> None:
    held, shared, reported = (_case(owner, n, status="active") for n in ("HELD-1", "SHARED-1", "REPORT-1"))
    _other("EDIT-1")
    tokens = {c: _mistake(owner, c).json()["verification_token"] for c in (held, shared, reported)}
    owner.post(f"/api/cases/{held}/hold", json={"type": "legal", "reason": "Court order"})
    member = owner.post(f"/api/cases/{shared}/members", json={"identifier": "EDIT-1", "role": "editor"}).json()["id"]
    owner.delete(f"/api/cases/{shared}/members/{member}")  # removing the person again does not help
    assert owner.post(f"/api/cases/{reported}/reports").status_code < 300
    for case_id, number, why in ((held, "HELD-1", "hold"), (shared, "SHARED-1", "shared"), (reported, "REPORT-1", "report")):
        assert why in owner.get(f"/api/cases/{case_id}/deletion").json()["mistake_reasons"][0]
        assert _mistake(owner, case_id).status_code == 409
        assert _confirm(owner, case_id, tokens[case_id], number=number).status_code == 409
        assert _exists(case_id)


# ---- other sensitive changes -------------------------------------------------


def test_changing_the_case_id_needs_the_password_and_is_audited(owner: TestClient) -> None:
    case_id = _case(owner, status="active")
    _case(owner, "TAKEN-1", status="active")
    url = f"/api/cases/{case_id}/case-number"
    assert owner.patch(f"/api/cases/{case_id}", json={"case_number": "NEW-1"}).json()["case_number"] == "DEL-001"
    assert owner.post(url, json={"case_number": "NEW-1"}).status_code == 422
    assert owner.post(url, json={"case_number": "NEW-1", "password": "wrong"}).status_code == 403
    assert owner.post(url, json={"case_number": "taken-1", "password": PW}).status_code == 409
    assert owner.get(f"/api/cases/{case_id}").json()["case_number"] == "DEL-001"
    assert owner.post(url, json={"case_number": "new-1", "password": PW}).json()["case_number"] == "NEW-1"
    entry = _audit(owner, case_id)[0]
    assert entry["action"] == "case.number_changed"
    assert (entry["details"]["before"], entry["details"]["after"]) == ("DEL-001", "NEW-1")


def test_transferring_ownership_needs_the_password_and_is_audited(owner: TestClient) -> None:
    case_id = _case(owner, status="active")
    new = _other("NEW-1")
    member = owner.post(f"/api/cases/{case_id}/members", json={"identifier": "NEW-1", "role": "viewer"}).json()["id"]
    url = f"/api/cases/{case_id}/owner"
    assert new.post(url, json={"member_id": member, "password": PW}).status_code == 403
    assert owner.post(url, json={"member_id": "nobody", "password": PW}).status_code == 404
    assert owner.post(url, json={"member_id": member, "password": "wrong"}).status_code == 403
    assert owner.get(f"/api/cases/{case_id}").json()["my_role"] == "owner"
    assert owner.post(url, json={"member_id": member, "password": PW}).status_code == 200
    assert new.get(f"/api/cases/{case_id}").json()["my_role"] == "owner"
    assert owner.get(f"/api/cases/{case_id}").json()["my_role"] == "editor"
    entry = _audit(new, case_id)[0]
    assert entry["action"] == "access.owner_transferred"
    assert "Test Investigator" in entry["details"]["before"] and "NEW-1" in entry["details"]["after"]


def test_ordinary_edits_need_no_password_and_record_both_values(owner: TestClient) -> None:
    case_id = _case(owner, status="active")
    assert owner.patch(f"/api/cases/{case_id}", json={"title": "Better title", "category": "Theft"}).status_code == 200
    entry = _audit(owner, case_id)[0]
    assert entry["details"] == {"before": {"title": "Finished case"}, "after": {"title": "Better title"}}
    n = len(_audit(owner, case_id))
    owner.patch(f"/api/cases/{case_id}", json={"title": "Better title"})
    assert len(_audit(owner, case_id)) == n  # nothing changed, nothing recorded
