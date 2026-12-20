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
    ("GET", "/api/cases/same-title"): None,  # only names cases the user can open: tested below
    ("GET", "/api/evidence/categories"): None,
    ("POST", "/api/cases"): None,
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
    ("POST", "/api/cases/{case_id}/visibility"): "owner",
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
    ("POST", "/api/findings/{finding_id}/review"): {"json": {"action": "reviewed"}},
    ("POST", "/api/cases/{case_id}/analysis/run"): {"json": {}},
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
    ("POST", "/api/cases/{case_id}/visibility"): {"json": {"visibility": "private"}},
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


def _set_visibility(owner: TestClient, case_id: str, visibility: str) -> None:
    r = owner.post(f"/api/cases/{case_id}/visibility", json={"visibility": visibility, "confirm": True})
    assert r.status_code == 200 and r.json()["visibility"] == visibility, r.text


def test_a_shared_case_is_closed_to_everyone_who_is_not_verified(world: SimpleNamespace) -> None:
    _set_visibility(world.owner, world.ids["case_id"], "verified")
    test_an_outsider_gets_the_same_answer_as_for_a_made_up_id(world)
    test_lists_only_contain_the_users_cases(world)


def test_a_verified_investigator_is_an_outsider_to_a_private_case(world: SimpleNamespace) -> None:
    world.stranger = _investigator("VER-1", is_verified=True)
    test_an_outsider_gets_the_same_answer_as_for_a_made_up_id(world)
    assert world.stranger.get("/api/cases?shared=true").json() == []


def test_nothing_works_without_signing_in(world: SimpleNamespace) -> None:
    from app.main import app

    for (method, path) in CASE_ENDPOINTS:
        assert _send(TestClient(app), method, path, world.ids).status_code == 401, f"{method} {path}"


@pytest.mark.parametrize("role", ["viewer", "analyst", "editor", "shared"])
def test_each_role_can_do_exactly_what_it_should(world: SimpleNamespace, role: str) -> None:
    if role == "shared":  # a verified investigator in a shared case can do what a Viewer can, and no more
        _set_visibility(world.owner, world.ids["case_id"], "verified")
        c, role = _investigator("VER-1", is_verified=True), "viewer"
    else:
        c = getattr(world, role)
    # Deletions last, so that earlier requests still find what they need.
    for (method, path), needed in sorted(CASE_ENDPOINTS.items(), key=lambda e: e[0][0] == "DELETE"):
        r = _send(c, method, path, world.ids)
        if path.endswith(NEEDS_OTHER_STATUS) and ROLES.index(role) >= ROLES.index(needed):
            assert r.status_code == 409, f"{role} {method} {path}: {r.status_code} {r.text}"
        elif ROLES.index(role) >= ROLES.index(needed):
            # Transcribing a text statement is refused with 422: allowed for the role, not applicable to the file.
            assert r.status_code < 300 or (path.endswith("transcribe") and r.status_code == 422), f"{role} {method} {path}: {r.status_code} {r.text}"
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
    assert demo["is_synthetic"] and demo["my_role"] == "editor"  # investigators who already existed
    codes: list[str] = []
    monkeypatch.setattr(mailer, "send_otp", lambda to, name, code, purpose, case_number=None: codes.append(code) or "email")
    body = {"investigator_id": "NEW-1", "full_name": "New Person", "email": "new@test.local", "password": "Teal-Lantern-42"}
    ch = client.post("/api/auth/signup/request-otp", json=body).json()["challenge_id"]
    token = client.post("/api/auth/verify-otp", json={"challenge_id": ch, "code": codes[0]}).json()["access_token"]
    new = {"Authorization": f"Bearer {token}"}
    assert [c["case_number"] for c in client.get("/api/cases", headers=new).json()] == ["CASE-2026-001"]  # and nothing else
    assert "New Person" not in client.get(f"/api/cases/{demo['id']}/members").text
    assert client.post(f"/api/cases/{demo['id']}/members", json={"identifier": "NEW-1", "role": "viewer"}).status_code == 403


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


# ---- sharing with all verified investigators --------------------------------


def _verify(identifier: str, verified: bool = True) -> None:
    from app.services import access

    with _session() as db:
        access.set_verified(db, identifier, verified)


def test_only_a_server_administrator_can_verify_an_account(world: SimpleNamespace, monkeypatch: pytest.MonkeyPatch, capsys) -> None:  # noqa: ANN001
    from app import verify_investigator
    from app.core.errors import ConflictError, NotFoundError
    from app.services import mailer

    codes: list[str] = []
    monkeypatch.setattr(mailer, "send_otp", lambda to, name, code, purpose, case_number=None: codes.append(code) or "email")
    body = {"investigator_id": "NEW-1", "full_name": "New Person", "email": "new@test.local", "password": "Teal-Lantern-42", "is_verified": True}
    ch = world.owner.post("/api/auth/signup/request-otp", json=body).json()["challenge_id"]
    assert world.owner.post("/api/auth/verify-otp", json={"challenge_id": ch, "code": codes[0]}).json()["user"]["is_verified"] is False

    monkeypatch.setattr("sys.argv", ["verify_investigator", "str-1"])
    verify_investigator.main()
    assert "now a verified investigator" in capsys.readouterr().out
    assert world.stranger.get("/api/auth/me").json()["is_verified"] is True
    with pytest.raises(ConflictError):
        _verify("STR-1")
    with pytest.raises(NotFoundError):
        _verify("NOBODY-1")
    monkeypatch.setattr("sys.argv", ["verify_investigator", "str-1", "--remove"])
    verify_investigator.main()
    assert world.stranger.get("/api/auth/me").json()["is_verified"] is False
    log = world.stranger.get("/api/audit?action=user.").json()["items"]
    assert [(e["action"], e["actor_name"]) for e in log] == [("user.unverified", "KATHAN system"), ("user.verified", "KATHAN system")]
    assert not world.editor.get("/api/audit?q=STR-1").json()["items"]


def test_a_disabled_account_can_lose_but_not_gain_verification(client: TestClient) -> None:
    from app.core.errors import NotFoundError

    _investigator("OFF-1", is_active=False, is_verified=True)
    _verify("OFF-1", False)
    with pytest.raises(NotFoundError):
        _verify("OFF-1")


def test_only_the_owner_changes_visibility_and_must_confirm_sharing(world: SimpleNamespace) -> None:
    url = f"/api/cases/{world.ids['case_id']}"
    assert world.owner.get(url).json()["visibility"] == "private"  # the default
    assert world.owner.post(f"{url}/visibility", json={"visibility": "verified"}).status_code == 422
    assert world.owner.post(f"{url}/visibility", json={"visibility": "public", "confirm": True}).status_code == 422
    assert world.editor.patch(url, json={"visibility": "verified", "title": "Edited"}).json()["visibility"] == "private"
    assert world.owner.get(f"{url}/deletion").status_code == 200
    _set_visibility(world.owner, world.ids["case_id"], "verified")
    _set_visibility(world.owner, world.ids["case_id"], "verified")  # no change: not recorded again
    _set_visibility(world.owner, world.ids["case_id"], "private")
    log = world.owner.get(f"/api/audit?case_id={world.ids['case_id']}&action=access.visibility").json()["items"]
    assert [(e["summary"], e["actor_name"]) for e in log] == [
        ("Made the case private", "Test Investigator"),
        ("Shared the case, read-only, with all verified investigators", "Test Investigator"),
    ]


def test_shared_cases_stay_out_of_ones_own_lists(world: SimpleNamespace) -> None:
    cid = world.ids["case_id"]
    before = world.owner.get(f"/api/cases/{cid}").json()["last_accessed_at"]
    _set_visibility(world.owner, cid, "verified")
    reader = _investigator("VER-1", is_verified=True)
    (c,) = reader.get("/api/cases?shared=true").json()
    assert c["case_number"] == "SECRET-1" and c["my_role"] == "viewer"
    for url in ("/api/cases", "/api/evidence", "/api/findings", "/api/reports"):
        assert reader.get(url).json() == [], url
    assert reader.get("/api/audit?q=Confidential").json()["total"] == 0
    d = reader.get("/api/dashboard").json()
    assert not any(d["metrics"].values()) and d["recent_cases"] == [] and d["recent_activity"] == []
    # Inside the case everything is there, and looking does not change the members' "Last opened".
    assert reader.get(f"/api/audit?case_id={cid}").json()["total"] > 5
    assert len(reader.get(f"/api/evidence?case_id={cid}").json()) == 2
    assert reader.get(f"/api/cases/{cid}").json()["last_accessed_at"] == before
    # A member sees it among their own cases only.
    _verify("EDITOR-1")
    assert world.editor.get("/api/cases?shared=true").json() == []
    assert len(world.editor.get("/api/cases").json()) == 1


def test_a_member_keeps_the_higher_role_and_a_shared_viewer_can_be_made_a_member(world: SimpleNamespace) -> None:
    url = f"/api/cases/{world.ids['case_id']}"
    _set_visibility(world.owner, world.ids["case_id"], "verified")
    _verify("EDITOR-1")
    _verify("STR-1")
    assert world.editor.get(url).json()["my_role"] == "editor"
    assert world.editor.patch(url, json={"title": "Still an editor"}).status_code == 200
    assert world.stranger.get(url).json()["my_role"] == "viewer"
    member = _share(world.owner, world.ids["case_id"], "STR-1", "analyst")
    assert world.stranger.get(url).json()["my_role"] == "analyst"
    assert {m["investigator_id"] for m in world.owner.get(f"{url}/members").json() if m["is_verified"]} == {"EDITOR-1", "STR-1"}
    assert "can still view" in world.owner.delete(f"{url}/members/{member}").json()["message"]
    assert world.stranger.get(url).json()["my_role"] == "viewer"


@pytest.mark.parametrize("end", ["private", "unverified"])
def test_access_ends_at_once_including_open_video_links(world: SimpleNamespace, end: str) -> None:
    cid, video = world.ids["case_id"], world.ids["video_id"]
    _set_visibility(world.owner, cid, "verified")
    reader = _investigator("VER-1", is_verified=True)
    token = reader.post(f"/api/evidence/{video}/media-link").json()["token"]
    link = f"/api/evidence/{video}/media?token={token}"
    assert TestClient(reader.app).get(link).status_code == 200
    assert reader.get(f"/api/evidence/{video}/file").status_code == 200
    if end == "private":
        _set_visibility(world.owner, cid, "private")
    else:
        _verify("VER-1", False)
    made_up = reader.get(f"/api/cases/{uuid.uuid4()}")
    gone = reader.get(f"/api/cases/{cid}")
    assert (gone.status_code, gone.json()) == (made_up.status_code, made_up.json())
    assert TestClient(reader.app).get(link).status_code == 404
    assert reader.get(f"/api/evidence/{video}/file").status_code == 404
    assert reader.get("/api/cases?shared=true").json() == []
    assert reader.get(f"/api/audit?case_id={cid}").json()["total"] == 0
    # What was viewed and downloaded stays in the chain of custody.
    done = {(e["action"], e["actor_name"]) for e in world.owner.get(f"/api/audit?case_id={cid}&action=evidence").json()["items"]}
    assert {("evidence.viewed", "Investigator VER-1"), ("evidence.downloaded", "Investigator VER-1")} <= done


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


def test_the_same_title_warning_only_names_cases_one_can_open(world: SimpleNamespace) -> None:
    def matches(c: TestClient, title: str = "  confidential   TITLE ") -> list[str]:
        return [m["case_number"] for m in c.get("/api/cases/same-title", params={"title": title}).json()]

    assert matches(world.owner) == matches(world.viewer) == ["SECRET-1"]
    assert matches(world.owner, "Confidential") == matches(world.stranger) == []
    _verify("STR-1")
    assert matches(world.stranger) == []
    _set_visibility(world.owner, world.ids["case_id"], "verified")
    assert matches(world.stranger) == ["SECRET-1"]
    r = world.stranger.post("/api/cases", json={"case_number": "OTHER-1", "title": "Confidential title", "category": "Theft"})
    assert r.status_code == 201  # a warning, never a refusal


def test_a_case_that_was_shared_was_not_created_by_mistake(client: TestClient) -> None:
    cid = client.post("/api/cases", json={"case_number": "OOPS-1", "title": "Oops", "category": "Theft"}).json()["id"]
    from app.models import Case
    from app.services.deletion import mistake_blockers

    with _session() as db:
        assert mistake_blockers(db, db.get(Case, cid)) == []
    _set_visibility(client, cid, "verified")
    _set_visibility(client, cid, "private")
    with _session() as db:
        assert mistake_blockers(db, db.get(Case, cid)) == ["The case has been shared with another investigator."]
