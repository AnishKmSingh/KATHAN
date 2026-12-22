"""Case-level access control, tested with direct API requests (never through the frontend)."""

import uuid
from pathlib import Path
from types import SimpleNamespace

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import select
from sqlalchemy.exc import IntegrityError

SAMPLE = Path(__file__).resolve().parents[2] / "sample_data"
ROLES = ["viewer", "analyst", "editor", "owner"]

# Who may use each endpoint: the lowest role, or None for endpoints that are not about one case.
# test_every_endpoint_is_listed fails if an endpoint is added without deciding this.
ENDPOINTS: dict[tuple[str, str], str | None] = {
    ("GET", "/api/department/catalogue"): None,
    ("POST", "/api/department/posting"): None,
    ("GET", "/api/department/staff"): None,
    ("POST", "/api/department/staff/{staff_id}"): None,
    ("POST", "/api/auth/signup/request-otp"): None,
    ("POST", "/api/auth/login/request-otp"): None,
    ("POST", "/api/auth/verify-otp"): None,
    ("POST", "/api/auth/login"): None,
    ("POST", "/api/auth/password/request-reset"): None,
    ("POST", "/api/auth/password/reset"): None,
    ("POST", "/api/auth/password"): None,
    ("GET", "/api/auth/me"): None,
    ("POST", "/api/auth/logout"): None,
    ("GET", "/api/health"): None,
    ("GET", "/api/system/config"): None,
    ("GET", "/api/analysis/defaults"): None,
    ("GET", "/api/cases/categories"): None,
    ("GET", "/api/cases/same-title"): None,  # only names the user's own cases: tested below
    ("GET", "/api/notifications"): None,
    ("POST", "/api/notifications/{notification_id}/read"): None,
    ("POST", "/api/evidence/{item_id}/decision"): "owner",
    ("POST", "/api/cases/{case_id}/document-import"): "editor",
    ("POST", "/api/evidence/{item_id}/media-review"): "analyst",
    ("GET", "/api/evidence/categories"): None,
    ("POST", "/api/evidence/{item_id}/anomaly-review"): "analyst",
    ("POST", "/api/cases"): None,
    ("POST", "/api/cases/document-import"): None,
    # Lists across cases: tested in test_lists_only_contain_the_users_cases
    ("GET", "/api/cases"): None,
    ("GET", "/api/evidence"): None,
    ("GET", "/api/findings"): None,
    ("GET", "/api/reports"): None,
    ("GET", "/api/audit"): None,
    ("GET", "/api/dashboard"): None,
    ("GET", "/api/cases/{case_id}"): "viewer",
    ("GET", "/api/cases/{case_id}/members"): "viewer",
    ("GET", "/api/cases/{case_id}/statements"): "viewer",
    ("GET", "/api/cases/{case_id}/claims"): "viewer",
    ("GET", "/api/cases/{case_id}/evidence"): "viewer",
    ("GET", "/api/cases/{case_id}/analysis"): "viewer",
    ("GET", "/api/cases/{case_id}/analysis/runs"): "viewer",
    ("GET", "/api/cases/{case_id}/timeline"): "viewer",
    ("GET", "/api/cases/{case_id}/network"): "viewer",
    ("GET", "/api/cases/{case_id}/reports"): "viewer",
    ("GET", "/api/statements/{statement_id}"): "viewer",
    ("GET", "/api/statements/{statement_id}/file"): "viewer",
    ("GET", "/api/evidence/{item_id}"): "viewer",
    ("GET", "/api/evidence/{item_id}/records"): "viewer",
    ("GET", "/api/evidence/{item_id}/file"): "viewer",
    ("GET", "/api/evidence/{item_id}/custody"): "viewer",
    ("POST", "/api/evidence/{item_id}/verify"): "viewer",
    ("POST", "/api/evidence/{item_id}/media-link"): "viewer",
    ("GET", "/api/evidence/{item_id}/video-events"): "viewer",
    ("GET", "/api/records/{record_id}"): "viewer",
    ("GET", "/api/findings/{finding_id}"): "viewer",
    ("GET", "/api/persons/{person_id}/photo"): "viewer",
    ("GET", "/api/reports/{report_id}/download"): "viewer",
    ("POST", "/api/cases/{case_id}/evidence"): "analyst",
    ("GET", "/api/evidence/{item_id}/versions"): "viewer",
    ("PATCH", "/api/evidence/{item_id}"): "analyst",
    ("POST", "/api/findings/{finding_id}/review"): "analyst",
    ("POST", "/api/cases/{case_id}/reports"): "analyst",
    ("POST", "/api/cases/{case_id}/analysis/run"): "analyst",
    ("PATCH", "/api/cases/{case_id}"): "editor",
    ("POST", "/api/cases/{case_id}/status"): "editor",
    ("POST", "/api/cases/{case_id}/urgent"): "editor",
    ("POST", "/api/cases/{case_id}/persons"): "editor",
    ("PATCH", "/api/persons/{person_id}"): "editor",
    ("POST", "/api/persons/{person_id}/photo"): "editor",
    ("POST", "/api/evidence/{item_id}/replace"): "analyst",  # after the edit: a replaced version is read-only
    ("DELETE", "/api/persons/{person_id}/photo"): "editor",  # before the person itself is deleted
    ("DELETE", "/api/persons/{person_id}"): "editor",
    ("POST", "/api/cases/{case_id}/locations"): "editor",
    ("DELETE", "/api/locations/{location_id}"): "editor",
    ("POST", "/api/cases/{case_id}/statements"): "editor",
    ("PATCH", "/api/statements/{statement_id}"): "editor",
    ("POST", "/api/statements/{statement_id}/transcribe"): "editor",
    ("PATCH", "/api/claims/{claim_id}"): "editor",
    ("POST", "/api/claims/{claim_id}/review"): "editor",
    ("POST", "/api/statements/{statement_id}/extract-claims"): "editor",
    ("POST", "/api/cases/{case_id}/members"): "owner",
    ("PATCH", "/api/cases/{case_id}/members/{member_id}"): "owner",
    ("DELETE", "/api/cases/{case_id}/members/{member_id}"): "owner",
    ("POST", "/api/cases/{case_id}/archive"): "editor",
    ("POST", "/api/cases/{case_id}/restore"): "editor",
    ("POST", "/api/cases/{case_id}/hold"): "editor",
    ("POST", "/api/cases/{case_id}/hold/release"): "owner",
    ("POST", "/api/cases/{case_id}/case-number"): "owner",
    ("POST", "/api/cases/{case_id}/owner"): "owner",
    ("GET", "/api/cases/{case_id}/deletion"): "owner",
    ("POST", "/api/cases/{case_id}/deletion/verify"): "owner",
    ("POST", "/api/cases/{case_id}/deletion/confirm"): "owner",
}
# Allowed for the role, but the case in these tests is not solved or archived: refused with 409.
NEEDS_OTHER_STATUS = ("/archive", "/restore")
BODIES: dict[tuple[str, str], dict] = {
    ("POST", "/api/cases/{case_id}/document-import"): {"files": {"file": ("invalid.csv", b"test", "text/csv")}},
    ("POST", "/api/evidence/{item_id}/media-review"): {"json": {"statement_id": "missing"}},
    ("POST", "/api/findings/{finding_id}/review"): {"json": {"action": "reviewed"}},
    ("POST", "/api/evidence/{item_id}/anomaly-review"): {"json": {}},
    ("POST", "/api/cases/{case_id}/analysis/run"): {"json": {}},
    ("POST", "/api/evidence/{item_id}/decision"): {"json": {"approve": True}},
    ("PATCH", "/api/evidence/{item_id}"): {"json": {"title": "Corrected title"}},
    ("POST", "/api/evidence/{item_id}/replace"): {
        "data": {"reason": "Wrong file uploaded", "confirm": "true"},
        "files": {"file": ("right.csv", b"timestamp,phone_from,phone_to\n2026-03-14 23:00,+911,+912\n", "text/csv")},
    },
    ("PATCH", "/api/cases/{case_id}"): {"json": {"description": "Edited"}},
    ("POST", "/api/cases/{case_id}/status"): {"json": {"status": "under_review"}},
    ("POST", "/api/cases/{case_id}/urgent"): {"json": {"is_urgent": True}},
    ("POST", "/api/cases/{case_id}/persons"): {"json": {"name": "New", "role": "witness"}},
    ("PATCH", "/api/persons/{person_id}"): {"json": {"notes": "x"}},
    ("POST", "/api/cases/{case_id}/locations"): {"json": {"name": "Gate"}},
    ("POST", "/api/cases/{case_id}/statements"): {"data": {"title": "T", "text": "I was at home at 9 PM."}},
    ("PATCH", "/api/statements/{statement_id}"): {"json": {"title": "Renamed"}},
    ("PATCH", "/api/claims/{claim_id}"): {"json": {"action": "x"}},
    ("POST", "/api/claims/{claim_id}/review"): {"json": {"decision": "accept"}},
    ("POST", "/api/cases/{case_id}/members"): {"json": {"identifier": "NOBODY-1", "role": "viewer"}},
    ("PATCH", "/api/cases/{case_id}/members/{member_id}"): {"json": {"role": "viewer"}},
    ("POST", "/api/cases/{case_id}/archive"): {"json": {"confirm": True}},
    ("POST", "/api/cases/{case_id}/hold"): {"json": {"type": "legal", "reason": "Court order"}},
    ("POST", "/api/cases/{case_id}/hold/release"): {"json": {"password": "x"}},
    ("POST", "/api/cases/{case_id}/case-number"): {"json": {"case_number": "SECRET-2", "password": "x"}},
    ("POST", "/api/cases/{case_id}/owner"): {"json": {"member_id": "x", "password": "x"}},
    ("POST", "/api/cases/{case_id}/deletion/verify"): {"json": {"password": "x"}},
    ("POST", "/api/cases/{case_id}/deletion/confirm"): {"json": {"verification_token": "x", "case_number": "SECRET-1", "confirm": True}},
}
CASE_ENDPOINTS = {k: v for k, v in ENDPOINTS.items() if v}


def _session():  # noqa: ANN202
    from app.db.session import get_sessionmaker

    return get_sessionmaker()()


def _investigator(badge: str, **fields) -> TestClient:  # noqa: ANN003
    from app.core.security import create_access_token
    from app.main import app
    from app.models import User

    with _session() as db:
        user = User(email=f"{badge.lower()}@test.local", full_name=f"Investigator {badge}", badge_id=badge, role="Investigator", **fields)
        db.add(user)
        db.commit()
        token, _ = create_access_token(user.id)
    c = TestClient(app)
    c.headers["Authorization"] = f"Bearer {token}"
    return c


def _csv() -> dict:
    return {"data": {"category": "call"}, "files": {"file": ("cdr.csv", (SAMPLE / "calls/arjun_cdr.csv").read_bytes(), "text/csv")}}


def _photo() -> dict:
    import io

    from PIL import Image

    buf = io.BytesIO()
    Image.new("RGB", (40, 50), "teal").save(buf, format="PNG")
    return {"data": {"permission_confirmed": "true"}, "files": {"file": ("face.png", buf.getvalue(), "image/png")}}


# The smallest thing that passes the MP4 check: a file starting with an 'ftyp' box.
MP4 = b"\x00\x00\x00\x18ftypisom\x00\x00\x02\x00isomiso2" + b"\x00" * 4096


def _send(c: TestClient, method: str, path: str, ids: dict[str, str]):  # noqa: ANN202
    kwargs = (
        _csv() if (method, path) == ("POST", "/api/cases/{case_id}/evidence")
        else _photo() if (method, path) == ("POST", "/api/persons/{person_id}/photo")
        else BODIES.get((method, path), {})
    )
    if path.endswith(("/media-link", "/video-events")):  # video routes address the case's video
        ids = ids | {"item_id": ids["video_id"]}
    return c.request(method, path.format(**ids), **kwargs)


def _filled_case(owner: TestClient, number: str = "SECRET-1") -> dict[str, str]:
    """A case with at least one of everything, and the IDs needed to address each part directly."""
    case = owner.post(
        "/api/cases",
        json={
            "case_number": number, "title": "Confidential title", "category": "Theft", "incident_date": "2026-03-14",
            "persons": [{"name": "Arjun", "role": "subject", "phone_numbers": ["+91-90000-00001"]}, {"name": "Vikram", "role": "complainant"}],
        },
    ).json()
    cid = case["id"]
    person = next(p["id"] for p in case["persons"] if p["name"] == "Arjun")
    assert owner.post(f"/api/persons/{person}/photo", **_photo()).status_code == 200
    st = owner.post(
        f"/api/cases/{cid}/statements", data={"title": "Statement", "person_id": person},
        files={"file": ("s.txt", b"I reached home at approximately 11:00 PM.", "text/plain")},
    ).json()["id"]
    claim = owner.post(f"/api/statements/{st}/extract-claims").json()["claims"][0]["id"]
    ev = owner.post(f"/api/cases/{cid}/evidence", **_csv()).json()["id"]
    video = owner.post(
        f"/api/cases/{cid}/evidence", data={"category": "video"}, files={"file": ("gate.mp4", MP4, "video/mp4")}
    )
    assert video.status_code == 201, video.text
    overview = owner.post(f"/api/cases/{cid}/analysis/run", json={})
    assert overview.status_code == 200, overview.text
    return {
        "case_id": cid,
        "person_id": person,
        "location_id": owner.post(f"/api/cases/{cid}/locations", json={"name": "House"}).json()["id"],
        "statement_id": st,
        "claim_id": claim,
        "item_id": ev,
        "video_id": video.json()["id"],
        "record_id": owner.get(f"/api/evidence/{ev}/records").json()["items"][0]["id"],
        "finding_id": overview.json()["findings"][0]["id"],
        "report_id": owner.post(f"/api/cases/{cid}/reports").json()["id"],
        "member_id": owner.get(f"/api/cases/{cid}/members").json()[0]["id"],
    }


def _share(owner: TestClient, case_id: str, badge: str, role: str) -> str:
    r = owner.post(f"/api/cases/{case_id}/members", json={"identifier": badge, "role": role})
    assert r.status_code == 201, r.text
    return r.json()["id"]


@pytest.fixture()
def world(client: TestClient) -> SimpleNamespace:
    ids = _filled_case(client)
    people = {"owner": client, "stranger": _investigator("STR-1")}
    for role in ("viewer", "analyst", "editor"):
        people[role] = _investigator(f"{role.upper()}-1")
        _share(client, ids["case_id"], f"{role.upper()}-1", role)
    return SimpleNamespace(ids=ids, **people)


# ---- every endpoint ---------------------------------------------------------


def _all_routes() -> set[tuple[str, str]]:
    from app.main import app

    return {(m.upper(), path) for path, ops in app.openapi()["paths"].items() for m in ops if path.startswith("/api/")}


def test_every_endpoint_is_listed(db_ready: None) -> None:
    listed = set(ENDPOINTS) - {("GET", "/api/health")}  # hidden from the API docs
    assert _all_routes() == listed


def test_an_outsider_gets_the_same_answer_as_for_a_made_up_id(world: SimpleNamespace) -> None:
    for (method, path) in CASE_ENDPOINTS:
        real = _send(world.stranger, method, path, world.ids)
        fake = _send(world.stranger, method, path, {k: str(uuid.uuid4()) for k in world.ids})
        assert real.status_code == 404, f"{method} {path}: {real.status_code} {real.text}"
        assert real.json() == fake.json(), f"{method} {path} reveals that the ID exists"


def test_nothing_works_without_signing_in(world: SimpleNamespace) -> None:
    from app.main import app

    for (method, path) in CASE_ENDPOINTS:
        assert _send(TestClient(app), method, path, world.ids).status_code == 401, f"{method} {path}"


@pytest.mark.parametrize("role", ["viewer", "analyst", "editor"])
def test_each_role_can_do_exactly_what_it_should(world: SimpleNamespace, role: str) -> None:
    c = getattr(world, role)
    # Deletions last, so that earlier requests still find what they need.
    for (method, path), needed in sorted(CASE_ENDPOINTS.items(), key=lambda e: e[0][0] == "DELETE"):
        r = _send(c, method, path, world.ids)
        if path.endswith(NEEDS_OTHER_STATUS) and ROLES.index(role) >= ROLES.index(needed):
            assert r.status_code == 409, f"{role} {method} {path}: {r.status_code} {r.text}"
        elif ROLES.index(role) >= ROLES.index(needed):
            # Transcribing a text statement is refused with 422: allowed for the role, not applicable to the file.
            assert r.status_code < 300 or (path.endswith(("transcribe", "document-import", "media-review", "anomaly-review")) and r.status_code == 422), f"{role} {method} {path}: {r.status_code} {r.text}"
        else:
            assert r.status_code == 403, f"{role} {method} {path}: {r.status_code} {r.text}"


def test_the_owner_is_never_refused(world: SimpleNamespace) -> None:
    from app.core.security import hash_password
    from app.models import User

    with _session() as db:
        db.scalar(select(User).where(User.badge_id == "TEST-001")).password_hash = hash_password("x")
        db.commit()
    for (method, path) in sorted(CASE_ENDPOINTS, key=lambda e: e[0] == "DELETE"):
        assert _send(world.owner, method, path, world.ids).status_code not in (401, 403), f"{method} {path}"


# ---- lists, totals and the audit log ----------------------------------------


def test_lists_only_contain_the_users_cases(world: SimpleNamespace) -> None:
    for url in ("/api/cases", "/api/evidence", "/api/findings", "/api/reports", "/api/cases?q=SECRET", f"/api/evidence?case_id={world.ids['case_id']}"):
        assert world.stranger.get(url).json() == [], url
        assert len(world.viewer.get(url).json()) == (2 if "evidence" in url else 1), url  # evidence: CSV + video
    d = world.stranger.get("/api/dashboard")
    assert not any(d.json()["metrics"].values()) and d.json()["recent_cases"] == []
    assert d.json()["open_cases"] == [] and d.json()["recent_activity"] == [] and not any(d.json()["evidence_distribution"].values())
    assert world.viewer.get("/api/dashboard").json()["metrics"]["evidence_items"] == 2

    for url in ("/api/audit?limit=500", f"/api/audit?case_id={world.ids['case_id']}", "/api/audit?q=Confidential"):
        assert world.stranger.get(url).json() == {"total": 0, "items": []}, url
    assert world.viewer.get(f"/api/audit?case_id={world.ids['case_id']}").json()["total"] > 5


def test_sign_ins_of_others_are_not_in_the_audit_log(world: SimpleNamespace) -> None:
    from app.core.security import create_access_token

    viewer_id = world.viewer.get("/api/auth/me").json()["id"]
    world.owner.post("/api/auth/logout")
    world.viewer.post("/api/auth/logout")
    world.viewer.headers["Authorization"] = f"Bearer {create_access_token(viewer_id)[0]}"  # signs in again
    actors = {e["actor_name"] for e in world.viewer.get("/api/audit?action=user&limit=500").json()["items"]}
    assert actors == {"Investigator VIEWER-1"}


def test_a_used_case_id_does_not_reveal_the_case(world: SimpleNamespace) -> None:
    r = world.stranger.post("/api/cases", json={"case_number": "secret-1", "title": "Mine", "category": "Theft"})
    assert r.status_code == 409
    assert "Confidential" not in r.text


def test_records_of_another_case_cannot_be_pulled_in(world: SimpleNamespace) -> None:
    """An editor of one case must not link a person or place of a case they cannot see."""
    mine = _filled_case(world.stranger, "MINE-1")
    url = f"/api/claims/{mine['claim_id']}"
    for field, foreign in (("counterpart_person_id", "person_id"), ("location_id", "location_id")):
        r = world.stranger.patch(url, json={field: world.ids[foreign]})
        assert r.status_code == 422
        assert r.json() == world.stranger.patch(url, json={field: str(uuid.uuid4())}).json()
    assert world.stranger.patch(f"/api/statements/{mine['statement_id']}", json={"person_id": world.ids["person_id"]}).status_code == 422
    # A member of another case cannot be addressed through one's own case.
    theirs = world.owner.get(f"/api/cases/{world.ids['case_id']}/members").json()[1]["id"]
    assert world.stranger.delete(f"/api/cases/{mine['case_id']}/members/{theirs}").status_code == 404


# ---- managing access --------------------------------------------------------


def test_adding_changing_and_removing_a_collaborator(world: SimpleNamespace) -> None:
    url = f"/api/cases/{world.ids['case_id']}"
    assert world.owner.post(f"{url}/members", json={"identifier": "ghost@test.local", "role": "viewer"}).status_code == 404
    for role in ("owner", "admin", ""):
        assert world.owner.post(f"{url}/members", json={"identifier": "STR-1", "role": role}).status_code == 422

    r = world.owner.post(f"{url}/members", json={"identifier": " STR-1@Test.Local ", "role": "viewer"})
    assert r.status_code == 201 and r.json()["investigator_id"] == "STR-1" and r.json()["added_by_name"] == "Test Investigator"
    member = r.json()["id"]
    assert world.owner.post(f"{url}/members", json={"identifier": "str-1", "role": "editor"}).status_code == 409  # once per person
    assert world.stranger.get(url).json()["my_role"] == "viewer"
    assert world.stranger.patch(url, json={"title": "Changed"}).status_code == 403

    assert world.owner.patch(f"{url}/members/{member}", json={"role": "editor"}).json()["role"] == "editor"
    assert world.stranger.patch(url, json={"title": "Changed"}).status_code == 200

    assert world.owner.delete(f"{url}/members/{member}").status_code == 200
    assert world.stranger.get(url).status_code == 404  # effective immediately, with the same session
    assert world.stranger.get(f"/api/evidence/{world.ids['item_id']}/file").status_code == 404
    assert world.stranger.get(f"/api/audit?case_id={world.ids['case_id']}").json()["total"] == 0

    log = [e for e in world.owner.get(f"/api/audit?case_id={world.ids['case_id']}&action=access").json()["items"] if "STR-1" in e["summary"]]
    assert [(e["action"], e["summary"], e["actor_name"]) for e in reversed(log)] == [
        ("access.added", "Gave Investigator STR-1 (STR-1) Viewer access", "Test Investigator"),
        ("access.role_changed", "Changed Investigator STR-1 (STR-1) from Viewer to Editor", "Test Investigator"),
        ("access.removed", "Removed Investigator STR-1 (STR-1) (Editor) from the case", "Test Investigator"),
    ]


def test_ownership_cannot_be_taken_or_given_away(world: SimpleNamespace) -> None:
    url = f"/api/cases/{world.ids['case_id']}"
    members = {m["role"]: m["id"] for m in world.owner.get(f"{url}/members").json()}
    editor_id = world.editor.get("/api/auth/me").json()["id"]
    # Extra fields in an ordinary edit are ignored.
    r = world.editor.patch(url, json={"title": "Edited title", "created_by_id": editor_id, "owner_id": editor_id, "my_role": "owner", "role": "owner"})
    assert r.status_code == 200 and r.json()["my_role"] == "editor" and r.json()["created_by_name"] == "Test Investigator"
    for c in (world.editor, world.analyst, world.viewer):
        assert c.patch(f"{url}/members/{members['editor']}", json={"role": "editor"}).status_code == 403
        assert c.delete(f"{url}/members/{members['owner']}").status_code == 403
    # Not even the owner can do it through the API.
    assert world.owner.patch(f"{url}/members/{members['editor']}", json={"role": "owner"}).status_code == 422
    assert world.owner.patch(f"{url}/members/{members['owner']}", json={"role": "viewer"}).status_code == 409
    assert world.owner.delete(f"{url}/members/{members['owner']}").status_code == 409
    assert [m["role"] for m in world.owner.get(f"{url}/members").json()] == ["owner", "editor", "analyst", "viewer"]


def test_only_the_owner_sees_email_addresses(world: SimpleNamespace) -> None:
    url = f"/api/cases/{world.ids['case_id']}/members"
    assert all(m["email"] for m in world.owner.get(url).json())
    assert not any(m["email"] for m in world.editor.get(url).json())


def test_the_database_enforces_one_role_per_person_and_one_owner(world: SimpleNamespace) -> None:
    from app.models import CaseMember, User

    with _session() as db:
        user_id = {u.badge_id: u.id for u in db.scalars(select(User))}
        for badge, role in (("VIEWER-1", "editor"), ("STR-1", "owner"), ("STR-1", "king")):
            db.add(CaseMember(case_id=world.ids["case_id"], user_id=user_id[badge], role=role))
            with pytest.raises(IntegrityError):
                db.flush()
            db.rollback()


def test_system_and_disabled_accounts_cannot_be_added(world: SimpleNamespace) -> None:
    _investigator("OFF-1", is_active=False)
    _investigator("SYS-1", is_demo=True)
    for badge in ("OFF-1", "SYS-1"):
        assert world.owner.post(f"/api/cases/{world.ids['case_id']}/members", json={"identifier": badge, "role": "viewer"}).status_code == 404


# ---- the demonstration case and server administration -----------------------


def test_the_demo_case_is_shared_but_does_not_list_other_investigators(client: TestClient, monkeypatch: pytest.MonkeyPatch) -> None:
    from app import seed
    from app.services import mailer

    seed.seed()
    (demo,) = client.get("/api/cases").json()
    assert demo["is_synthetic"] and demo["my_role"] == "viewer"  # investigators who already existed
    codes: list[str] = []
    monkeypatch.setattr(mailer, "send_otp", lambda to, name, code, purpose, case_number=None: codes.append(code) or "email")
    body = {"investigator_id": "NEW-1", "full_name": "New Person", "email": "new@test.local", "password": "Teal-Lantern-42"}
    ch = client.post("/api/auth/signup/request-otp", json=body).json()["challenge_id"]
    token = client.post("/api/auth/verify-otp", json={"challenge_id": ch, "code": codes[0]}).json()["access_token"]
    new = {"Authorization": f"Bearer {token}"}
    assert client.get("/api/cases", headers=new).json() == []
    assert "New Person" not in client.get(f"/api/cases/{demo['id']}/members").text
    assert client.post(f"/api/cases/{demo['id']}/members", json={"identifier": "NEW-1", "role": "viewer"}).status_code == 403


def test_demo_editors_cannot_review_even_their_own_submission(client: TestClient) -> None:
    from app import seed

    other = _investigator("OTHER-11")
    seed.seed()
    demo, = client.get("/api/cases").json()
    from sqlalchemy import update
    from app.models import CaseMember

    assert client.post(f"/api/cases/{demo['id']}/evidence", **_csv()).status_code == 403
    # Simulate pre-existing demo Editors, whose explicit access is preserved.
    with _session() as db:
        db.execute(update(CaseMember).where(CaseMember.case_id == demo["id"], CaseMember.role == "viewer").values(role="editor"))
        db.commit()
    item = client.post(f"/api/cases/{demo['id']}/evidence", **_csv()).json()
    assert item["approval_status"] == "pending" and not item["is_current"]
    assert client.get("/api/notifications").json() == []
    assert other.get("/api/notifications").json() == []
    url = f"/api/evidence/{item['id']}"
    for editor in (client, other):
        for approve in (True, False):
            assert editor.post(url + "/decision", json={"approve": approve, "note": "Wrong file"}).status_code == 403
    assert client.get(url).json()["approval_status"] == "pending"


def test_a_server_administrator_can_assign_an_owner(world: SimpleNamespace) -> None:
    from app.core.errors import ConflictError
    from app.models import Case
    from app.services import access

    with _session() as db:
        case = db.get(Case, world.ids["case_id"])
        access.assign_owner(db, case, "EDITOR-1")
        with pytest.raises(ConflictError):
            access.assign_owner(db, case, "EDITOR-1")
    url = f"/api/cases/{world.ids['case_id']}"
    assert world.editor.get(url).json()["my_role"] == "owner"
    assert world.owner.get(url).json()["my_role"] == "editor"
    entry = world.editor.get(f"/api/audit?case_id={world.ids['case_id']}&action=access.owner").json()["items"][0]
    assert entry["actor_name"] == "KATHAN system"


# ---- video links and the same-title warning ---------------------------------


def test_removing_a_member_ends_open_video_links(world: SimpleNamespace) -> None:
    cid, video = world.ids["case_id"], world.ids["video_id"]
    token = world.viewer.post(f"/api/evidence/{video}/media-link").json()["token"]
    link = f"/api/evidence/{video}/media?token={token}"
    assert TestClient(world.viewer.app).get(link).status_code == 200
    member = next(m["id"] for m in world.owner.get(f"/api/cases/{cid}/members").json() if m["role"] == "viewer")
    assert world.owner.delete(f"/api/cases/{cid}/members/{member}").status_code == 200
    assert TestClient(world.viewer.app).get(link).status_code == 404


@pytest.mark.parametrize("asgi", ["2.3", "2.4"])  # the framework sends files differently for each
def test_a_playing_video_stops_when_access_ends(tmp_path: Path, monkeypatch: pytest.MonkeyPatch, asgi: str) -> None:
    import asyncio

    from app.core import streaming

    monkeypatch.setattr(streaming, "CHECK_SECONDS", 0)
    path = tmp_path / "v.mp4"
    path.write_bytes(b"x" * 1_000_000)
    answers = iter([True, True, False])
    sent: list[int] = []

    async def send(message: dict) -> None:
        sent.append(len(message.get("body", b"")))

    async def receive() -> dict:
        await asyncio.sleep(60)  # the player stays connected
        return {"type": "http.disconnect"}

    response = streaming.GuardedFileResponse(lambda: next(answers), path)
    asyncio.run(response({"type": "http", "method": "GET", "headers": [(b"range", b"bytes=0-")], "asgi": {"spec_version": asgi}}, receive, send))
    assert 0 < sum(sent) < 1_000_000


def test_the_same_title_warning_only_names_ones_own_cases(world: SimpleNamespace) -> None:
    def matches(c: TestClient, title: str = "  confidential   TITLE ") -> list[str]:
        return [m["case_number"] for m in c.get("/api/cases/same-title", params={"title": title}).json()]

    assert matches(world.owner) == matches(world.viewer) == ["SECRET-1"]
    assert matches(world.owner, "Confidential") == matches(world.stranger) == []
    r = world.owner.post("/api/cases", json={"case_number": "OTHER-1", "title": "Confidential title", "category": "Theft"})
    assert r.status_code == 201  # a warning, never a refusal


@pytest.mark.parametrize("approve", [True, False])
def test_editor_submission(world: SimpleNamespace, approve: bool) -> None:
    owner, editor = world.owner, world.editor
    path = f"/api/cases/{world.ids['case_id']}/evidence"
    assert owner.get("/api/notifications").json() == []
    item = editor.post(path, **_csv()).json()
    assert item["approval_status"] == "pending" and not item["is_current"]
    url = f"/api/evidence/{item['id']}"
    assert owner.get("/api/dashboard").json()["metrics"]["evidence_items"] == 2
    notice, = owner.get("/api/notifications").json()
    assert notice["item_id"] == item["id"] and notice["read_at"] is None
    read = f"/api/notifications/{notice['id']}/read"
    assert editor.post(read).status_code == 404
    assert owner.post(read).status_code == 204
    assert owner.get("/api/notifications").json()[0]["read_at"]
    assert owner.get(url).json()["approval_status"] == "pending"
    viewer = world.viewer
    record_id = owner.get(url + "/records").json()["items"][0]["id"]
    for endpoint in (path, "/api/evidence"):
        assert item["id"] in {i["id"] for i in owner.get(endpoint).json()}
        assert item["id"] not in {i["id"] for i in viewer.get(endpoint).json()}
    for suffix in ("", "/file", "/versions", "/custody", "/records"):
        assert viewer.get(url + suffix).status_code == 404
    assert viewer.get(f"/api/records/{record_id}").status_code == 404
    assert viewer.post(url + "/verify").status_code == 404
    assert item["id"] not in viewer.get("/api/audit").text
    assert item["id"] not in viewer.get("/api/dashboard").text
    decision = url + "/decision"
    assert owner.post(decision, json={"approve": False}).is_error
    body = {"approve": approve, "note": "Incorrect source"}
    result = owner.post(decision, json=body).json()
    status = "approved" if approve else "rejected"
    assert result["approval_status"] == status and result["is_current"] == approve
    assert (item["id"] in {i["id"] for i in viewer.get(path).json()}) == approve
    assert viewer.get(url + "/file").status_code == (200 if approve else 404)
    assert viewer.get(f"/api/records/{record_id}").status_code == (200 if approve else 404)
    assert (item["id"] in viewer.get("/api/audit").text) == approve
    assert owner.post(decision, json=body).status_code == 409
    assert owner.get("/api/dashboard").json()["metrics"]["evidence_items"] == 2 + int(approve)
    assert owner.get(url + "/file").status_code == 200
    message = editor.get("/api/notifications").json()[0]["message"]
    assert any(event["action"] == f"evidence.{status}" for event in owner.get(url + "/custody").json()["events"])
    assert status in message
    if not approve:
        assert "Incorrect source" in message


def test_department_two_devices(client: TestClient, monkeypatch: pytest.MonkeyPatch) -> None:
    from app.main import app
    from app.models import User
    from app.services import departments, mailer

    codes = []
    monkeypatch.setattr(mailer, "send_otp", lambda *a, **kw: codes.append(a[2]) or "email")
    posting = dict(state="Telangana", district="Hyderabad", station="Training A",
                   department="Cyber Crime Cell", rank="Inspector", designation="SHO")
    supervisor = client.post("/api/department/posting", json=posting).json()
    assert client.get("/api/department/staff").status_code == 403
    with _session() as db:
        departments.set_supervisor(db, db.get(User, supervisor["id"]), True)
    device = TestClient(app)
    catalogue = device.get("/api/department/catalogue").json()
    assert len(catalogue["departments"]) == 15
    assert all(catalogue["ranks"][d] for d in catalogue["departments"])
    assert "Technical Analyst" in catalogue["ranks"]["Cyber Crime Cell"]
    assert "Inspector" not in catalogue["ranks"]["Legal and Prosecution"]
    assert device.post("/api/auth/signup/request-otp", json=dict(
        investigator_id="BAD-12", full_name="Invalid Rank", email="invalid@test.local",
        password="Teal-Lantern-42", posting=posting | {"rank": "Public Prosecutor"},
    )).status_code == 422
    assert catalogue["units"] == [{k: posting[k] for k in ("state", "district", "station", "department")}]
    signup = dict(investigator_id="UNIT-55", full_name="Test Worker", email="worker@test.local",
                  password="Teal-Lantern-42", posting=posting)
    ch = device.post("/api/auth/signup/request-otp", json=signup).json()
    result = device.post("/api/auth/verify-otp", json=dict(challenge_id=ch["challenge_id"], code=codes[0])).json()
    device.headers["Authorization"] = "Bearer " + result["access_token"]
    uid = result["user"]["id"]
    assert device.get("/api/cases").json() == []
    assert device.get("/api/department/staff").status_code == 403
    assert device.post("/api/department/posting", json=posting).status_code == 409
    outsider = _investigator("OUT-21")
    other = outsider.post("/api/department/posting", json=posting | {"station": "Training B"}).json()
    assert other["id"] not in client.get("/api/department/staff").text
    assert client.post("/api/department/staff/" + other["id"], json={"status":"verified"}).status_code == 404
    case = client.post("/api/cases", json=dict(case_number="ABC-12", title="Assignment test", category="Theft")).json()
    members = "/api/cases/" + case["id"] + "/members"
    assert client.post(members, json=dict(identifier="UNIT-55", role="editor")).status_code == 403
    review = "/api/department/staff/" + uid
    first = client.post("/api/cases", json=dict(case_number="ABC-11", title="First assignment", category="Theft")).json()
    grant = {"status": "verified", "case_ids": [first["id"]]}
    assert client.post(review, json=grant | {"case_ids": [first["id"], "unknown"]}).status_code == 404
    assert device.get("/api/cases").json() == []
    assert device.get("/api/auth/me").json()["posting_status"] == "pending"
    assert client.post(review, json=grant).status_code == 200
    assigned, = device.get("/api/cases").json()
    assert assigned["id"] == first["id"] and assigned["my_role"] == "viewer"
    assert client.post(members, json=dict(identifier="OUT-21", role="viewer")).status_code == 403
    added = client.post(members, json={"identifier": "UNIT-55"})
    assert added.status_code == 201 and added.json()["role"] == "viewer"
    path = members + "/" + added.json()["id"]
    assert device.get("/api/cases").json()[0]["my_role"] == "viewer"
    assert device.patch(path, json={"role": "editor"}).status_code == 403
    assert client.patch(path, json={"role": "owner"}).status_code == 422
    assert client.patch(path, json={"role": "editor"}).status_code == 200
    second = TestClient(app)
    login = second.post("/api/auth/login", json=dict(identifier="UNIT-55", password=signup["password"])).json()
    second.headers["Authorization"] = "Bearer " + login["access_token"]
    profile = second.get("/api/auth/me").json()
    assert profile["id"] == uid and profile["posting_status"] == "verified"
    assert profile["posting"]["station"] == "Training A" and not profile["is_supervisor"]
    roles = {c["id"]: c["my_role"] for c in second.get("/api/cases").json()}
    assert roles == {first["id"]: "viewer", case["id"]: "editor"}
    assert "ABC-12" in second.get("/api/notifications").text
    assert device.get("/api/auth/me").json()["posting_status"] == "verified"


def test_create_from_document(world, monkeypatch):
    import json
    from app.ai import groq_review

    endpoint = "/api/cases/document-import"
    quote = "I was in the shop."
    files = {"file": ("case.txt", quote.encode(), "text/plain")}
    draft = dict(case_number="IMPORT-006", title="Test import", category="Robbery", timezone="Asia/Kolkata",
                 date="2013-04-09", description="Training case", location="Shop",
                 people=[dict(name="Test witness", role="witness")],
                 statements=[dict(speaker="Test witness", text=quote, claims=[dict(quote="wrong", summary="Presence")])])
    monkeypatch.setattr(groq_review, "ask", lambda *_: draft)
    client = world.owner
    assert client.post(endpoint, files=files).status_code == 422
    preview = client.post(endpoint, files=files, data={"consent": "true"}).json()
    assert preview["draft"]["case_number"] == "IMPORT-006"

    def save():
        return client.post(endpoint, files=files, data={"draft": json.dumps(draft), "digest": preview["digest"]})

    assert save().status_code == 422
    assert "IMPORT-006" not in client.get("/api/cases").text
    draft["statements"][0]["claims"][0]["quote"] = quote
    result = save()
    assert result.status_code == 200, result.text
    url = "/api/cases/" + result.json()["case_id"]
    assert client.get(url).json()["my_role"] == "owner"
    assert result.json()["claims"] == 1
    assert "Test witness" in client.get(url + "/statements").text
    assert "pending" in client.get(url + "/evidence").text
    assert world.viewer.get(url).status_code == 404
    assert save().status_code == 409


def test_reviewed_import(world, monkeypatch):
    import json
    from app.ai import groq_review

    quote = "I arrived at the shop at 18:20."
    extracted = {"people": [{"name": "Sana", "role": "witness"}], "location": "Test shop",
                 "statements": [{"speaker": "Sana", "text": quote, "claims": [
                     {"quote": quote, "summary": "Arrived at shop", "event": "arrival", "start": "18:20"}]}],
                 "references": [{"title": "Camera log", "source": "Gate"}]}
    monkeypatch.setattr(groq_review, "ask", lambda *_: extracted)
    url = "/api/cases/" + world.ids["case_id"]
    endpoint = url + "/document-import"
    files = {"file": ("case.txt", ("Sana: " + quote).encode(), "text/plain")}
    assert world.editor.post(endpoint, files=files).status_code == 422
    preview = world.editor.post(endpoint, files=files, data={"consent": "true"}).json()
    draft = preview["draft"]
    assert draft["date"] == "2026-03-14"
    def save():
        return world.editor.post(endpoint, files=files, data={"draft": json.dumps(draft), "digest": preview["digest"]})
    draft["statements"][0]["claims"][0]["quote"] = "Incorrect quote"
    assert save().status_code == 422
    assert "Sana" not in world.owner.get(url).text
    draft["statements"][0]["claims"][0]["quote"] = quote
    response = save()
    assert response.status_code == 200, response.text
    assert response.json()["claims"] == 1
    assert save().status_code == 409
    assert "Sana" in world.owner.get(url + "/statements").text
    notice = world.owner.get("/api/notifications").json()[0]
    item = "/api/evidence/" + notice["item_id"]
    assert world.viewer.get(item).status_code == 404
    assert world.editor.post(item + "/decision", json={"approve": True}).status_code == 403
    assert world.owner.post(item + "/decision", json={"approve": True}).status_code == 200
    assert world.viewer.get(item + "/file").content == files["file"][1]


def test_anomaly_review(world, monkeypatch, tmp_path):
    import json
    from types import SimpleNamespace
    from app.services import video_review
    monkeypatch.setattr(video_review, "get_settings", lambda: SimpleNamespace(storage_dir=tmp_path))
    url = "/api/evidence/" + world.ids["video_id"] + "/anomaly-review"
    assert world.viewer.post(url, json={}).status_code == 403
    assert world.editor.post(url, json={"person_id":"missing"}).status_code == 422
    assert world.editor.post(url, json={"person_id":"missing","authorised":True}).status_code == 404
    folder = tmp_path / "video-review"
    folder.mkdir()
    (folder / "ready").touch()
    assert world.editor.post(url, json={}).json() == {"progress":0}
    job, = folder.glob("*.job")
    assert json.loads(job.read_text())["case"] == world.ids["case_id"]
    job.with_suffix(".json").write_text('{"progress":100,"tracks":[]}')
    assert world.editor.post(url, json={"poll":True}).json()["progress"] == 100
    assert world.owner.post(url, json={"poll":True}).status_code == 409


def test_media_comparison(world, monkeypatch, tmp_path):
    import subprocess
    from imageio_ffmpeg import get_ffmpeg_exe
    from app.ai import groq_review
    from app.services.media_review import sample, ReviewRequest

    path = tmp_path / "test.mp4"
    subprocess.run([get_ffmpeg_exe(), "-loglevel", "error", "-f", "lavfi", "-i", "color=c=blue:s=160x100:d=6",
                    "-f", "lavfi", "-i", "sine=frequency=440:duration=6", "-shortest", str(path)], check=True)
    monkeypatch.setattr(groq_review, "transcribe", lambda buf: [{"start": 0, "end": 1, "text": "Sample"}])
    request = dict(statement_id=world.ids["statement_id"], consent=True, start=1, seconds=3)
    frames, transcript = sample(path, True, ReviewRequest(**request))
    assert len(frames) == 3 and 1 <= frames[0]["at"] < 1.1 and transcript[0]["at"] == 1
    obs = dict(kind="frame", index=0, quote="I reached home", observation="Blue frame",
               assessment="unclear", reason="No location shown", circle={"x": .5, "y": .5, "radius": .1})
    monkeypatch.setattr(groq_review, "ask", lambda *_: {"observations": [obs, obs | {"quote": "invented"}, obs | {"index": 5}]})
    created = world.editor.post("/api/cases/" + world.ids["case_id"] + "/evidence",
                                files={"file": ("test.mp4", path.read_bytes(), "video/mp4")}, data={"category":"video"})
    item = "/api/evidence/" + created.json()["id"]
    assert world.owner.post(item + "/anomaly-review", json={}).status_code == 409
    url = item + "/media-review"
    assert world.owner.post(url, json=request).status_code == 409
    assert world.owner.post(item + "/decision", json={"approve": True}).status_code == 200
    assert world.viewer.post(url, json=request).status_code == 403
    assert world.editor.post(url, json=request | {"statement_id": "missing"}).status_code == 404
    response = world.editor.post(url, json=request)
    assert response.status_code == 200, response.text
    assert response.json()["observations"] == [obs]
    assert world.owner.get(item + "/file").content == path.read_bytes()
