"""Evidence integrity (SHA-256) and the chain of custody."""

import hashlib
import io
from datetime import UTC, datetime, timedelta
from pathlib import Path

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import delete, select, text, update
from sqlalchemy.exc import DBAPIError

from app.models import AuditLog, EvidenceItem, Statement
from tests.test_case_access import MP4, _filled_case, _investigator, _session
from tests.test_case_deletion import _archive
from tests.test_case_deletion import _case as _solved_case

CSV = b"timestamp,phone_from,phone_to\n2026-03-14 23:00,+919000000001,+919000000002\n"


def _pdf() -> bytes:
    from reportlab.pdfgen import canvas

    buf = io.BytesIO()
    page = canvas.Canvas(buf)
    page.drawString(72, 720, "Synthetic test document")
    page.save()
    return buf.getvalue()


def _case(c: TestClient, number: str = "INT-001") -> str:
    r = c.post("/api/cases", json={"case_number": number, "title": "Integrity", "category": "Theft", "incident_date": "2026-03-14"})
    assert r.status_code == 201, r.text
    return r.json()["id"]


def _upload(c: TestClient, case_id: str, name: str = "cdr.csv", data: bytes = CSV, category: str = "call", **form: str) -> dict:
    r = c.post(f"/api/cases/{case_id}/evidence", data={"category": category, **form}, files={"file": (name, data)})
    assert r.status_code == 201, r.text
    return r.json()


def _path(item_id: str) -> Path:
    from app.services import storage

    with _session() as db:
        return storage.absolute_path(db.get(EvidenceItem, item_id).stored_path)


def _custody(c: TestClient, item_id: str) -> dict:
    r = c.get(f"/api/evidence/{item_id}/custody")
    assert r.status_code == 200, r.text
    return r.json()


def _verify(c: TestClient, item_id: str) -> dict:
    r = c.post(f"/api/evidence/{item_id}/verify")
    assert r.status_code == 200, r.text
    return r.json()


def _actions(custody: dict) -> list[str]:
    return [e["action"].removeprefix("evidence.") for e in custody["events"]]


# ---- hashing on upload -------------------------------------------------------


@pytest.mark.parametrize(
    ("name", "category", "make"),
    [
        ("report.pdf", "other", _pdf),
        ("gate.mp4", "video", lambda: MP4),
        ("notes.txt", "other", lambda: b"Synthetic note"),
        ("cdr.csv", "call", lambda: CSV),
        ("cdr.json", "call", lambda: b'[{"timestamp": "2026-03-14 23:00", "phone_from": "+919000000001"}]'),
    ],
)
def test_an_upload_is_hashed_from_the_real_bytes(client: TestClient, name: str, category: str, make) -> None:  # noqa: ANN001
    data = make()
    # A hash sent by the browser is ignored.
    item = _upload(client, _case(client), name, data, category, sha256="0" * 64)
    assert item["sha256"] == hashlib.sha256(data).hexdigest()
    assert (item["original_filename"], item["file_type"], item["file_size"]) == (name, name.split(".")[-1], len(data))
    assert item["uploaded_by_name"] == "Test Investigator" and item["case_id"] and item["id"]
    assert _path(item["id"]).read_bytes() == data
    assert _verify(client, item["id"])["last_check"]["result"] == "verified"


def test_an_audio_recording_is_hashed_from_the_real_bytes(client: TestClient) -> None:
    """Audio enters KATHAN as a recorded statement, through the same storage function."""
    data = b"ID3synthetic-audio" * 500
    case_id = _case(client)
    r = client.post(f"/api/cases/{case_id}/statements", data={"title": "Interview"}, files={"file": ("interview.mp3", data, "audio/mpeg")})
    assert r.status_code == 201, r.text
    with _session() as db:
        assert db.get(Statement, r.json()["id"]).sha256 == hashlib.sha256(data).hexdigest()
    entry = client.get(f"/api/audit?case_id={case_id}&action=statement").json()["items"][0]
    assert entry["details"]["sha256"] == hashlib.sha256(data).hexdigest()


# ---- integrity check ---------------------------------------------------------


def test_an_unchanged_file_is_verified_and_stays_unchanged(client: TestClient) -> None:
    item = _upload(client, _case(client))
    assert _custody(client, item["id"])["last_check"] is None  # not "verified" before anyone checked
    path = _path(item["id"])
    before = path.stat().st_mtime_ns
    check = _verify(client, item["id"])["last_check"]
    assert check["result"] == "verified" and check["sha256"] == item["sha256"] and check["reason"] is None
    assert path.read_bytes() == CSV and path.stat().st_mtime_ns == before


def test_a_modified_file_is_a_mismatch(client: TestClient) -> None:
    item = _upload(client, _case(client))
    _verify(client, item["id"])
    path = _path(item["id"])
    changed = CSV.replace(b"23:00", b"23:01")  # same size, one character different
    path.write_bytes(changed)
    custody = _verify(client, item["id"])
    assert custody["last_check"]["result"] == "mismatch"
    assert custody["last_check"]["sha256"] == hashlib.sha256(changed).hexdigest()
    assert client.get(f"/api/evidence/{item['id']}").json()["sha256"] == item["sha256"]  # the recorded hash is never adjusted
    assert path.read_bytes() == changed
    assert [e["result"] for e in custody["events"]] == ["stored", "verified", "mismatch"]  # earlier results stay


def test_a_missing_file_is_unavailable(client: TestClient) -> None:
    item = _upload(client, _case(client))
    _verify(client, item["id"])
    _path(item["id"]).unlink()
    check = _verify(client, item["id"])["last_check"]
    assert check["result"] == "unavailable" and check["sha256"] is None and "not found" in check["reason"]


def test_a_file_that_cannot_be_read_to_the_end_is_unavailable(client: TestClient, monkeypatch: pytest.MonkeyPatch) -> None:
    from app.services import custody

    item = _upload(client, _case(client))

    def broken(_item: EvidenceItem) -> str:
        raise OSError("/secret/server/path: I/O error")

    monkeypatch.setattr(custody, "_hash_stored_file", broken)
    r = client.post(f"/api/evidence/{item['id']}/verify")
    assert r.json()["last_check"]["result"] == "unavailable"
    assert "/secret" not in r.text


# ---- chain of custody --------------------------------------------------------


def test_the_history_names_the_right_investigator_and_time(client: TestClient) -> None:
    start = datetime.now(UTC)
    case_id = _case(client)
    item = _upload(client, case_id)
    other = _investigator("VIEW-1")
    client.post(f"/api/cases/{case_id}/members", json={"identifier": "VIEW-1", "role": "viewer"})

    assert _actions(_custody(client, item["id"])) == ["uploaded"]  # asking for the history is not an event
    for _ in range(3):
        other.get(f"/api/evidence/{item['id']}")  # reopened at once: one viewing
    assert other.get(f"/api/evidence/{item['id']}/file").content == CSV
    _verify(other, item["id"])
    client.get(f"/api/evidence/{item['id']}")

    custody = _custody(client, item["id"])
    assert _actions(custody) == ["uploaded", "viewed", "downloaded", "integrity_checked", "viewed"]
    assert [e["actor_name"] for e in custody["events"]] == ["Test Investigator", *["Investigator VIEW-1"] * 3, "Test Investigator"]
    assert [e["investigator_id"] for e in custody["events"]] == ["TEST-001", *["VIEW-1"] * 3, "TEST-001"]
    assert [e["result"] for e in custody["events"]] == ["stored", "opened", "file_sent", "verified", "opened"]
    times = [datetime.fromisoformat(e["created_at"]) for e in custody["events"]]
    assert times == sorted(times) and start <= times[0] and times[-1] <= datetime.now(UTC)
    assert all(t.utcoffset() == timedelta(0) for t in times)  # always sent in UTC
    assert all(e["evidence_id"] == item["id"] and e["case_id"] == case_id for e in custody["events"])
    assert custody["tracked_from_upload"] is True


def test_opening_a_video_is_one_viewing(client: TestClient) -> None:
    item = _upload(client, _case(client), "gate.mp4", MP4, "video")
    client.get(f"/api/evidence/{item['id']}")
    token = client.post(f"/api/evidence/{item['id']}/media-link").json()["token"]
    for start in (0, 100, 200):  # seeking in the player
        client.get(f"/api/evidence/{item['id']}/media", params={"token": token}, headers={"Range": f"bytes={start}-"})
    assert _actions(_custody(client, item["id"])) == ["uploaded", "viewed"]


def test_a_failed_download_is_not_recorded_as_a_success(client: TestClient) -> None:
    item = _upload(client, _case(client))
    _path(item["id"]).unlink()
    assert client.get(f"/api/evidence/{item['id']}/file").status_code == 404
    last = _custody(client, item["id"])["events"][-1]
    assert (last["action"], last["result"]) == ("evidence.downloaded", "failed")


def test_custody_events_are_in_the_existing_audit_log_without_contents(client: TestClient) -> None:
    case_id = _case(client)
    item = _upload(client, case_id)
    client.get(f"/api/evidence/{item['id']}/file")
    _verify(client, item["id"])
    entries = client.get(f"/api/audit?case_id={case_id}&action=evidence").json()["items"]
    assert {e["id"] for e in entries} == {e["id"] for e in _custody(client, item["id"])["events"]}
    assert "+919000000001" not in str(entries) and "Bearer" not in str(entries)


def test_analysis_is_not_part_of_the_history(client: TestClient) -> None:
    ids = _filled_case(client)  # includes an analysis run that used this item
    assert _actions(_custody(client, ids["item_id"])) == ["uploaded"]


def test_a_new_version_is_a_separate_item_with_its_own_history(client: TestClient) -> None:
    case_id = _case(client)
    first = _upload(client, case_id)
    _verify(client, first["id"])
    second = _upload(client, case_id, data=CSV + b"2026-03-15 01:00,+919000000001,+919000000003\n")  # same file name
    assert second["id"] != first["id"] and second["sha256"] != first["sha256"] and second["evidence_code"] != first["evidence_code"]
    assert _path(first["id"]).read_bytes() == CSV
    assert _actions(_custody(client, first["id"])) == ["uploaded", "integrity_checked"]
    assert _actions(_custody(client, second["id"])) == ["uploaded"]


def test_older_items_say_that_tracking_started_later(client: TestClient) -> None:
    case_id = _case(client)
    with _session() as db:  # an item whose upload was logged before this feature existed
        item = EvidenceItem(
            case_id=case_id, evidence_code="EV-OLD", category="other", title="Old", original_filename="old.txt",
            stored_path="cases/none/old.txt", file_type="txt", file_size=1, sha256="a" * 64,
        )
        db.add(item)
        db.flush()
        db.add(AuditLog(case_id=case_id, actor_name="Test Investigator", action="evidence.uploaded", entity_type="evidence", entity_id=item.id, summary="Uploaded"))
        db.commit()
        item_id = item.id
    custody = _custody(client, item_id)
    assert custody["tracked_from_upload"] is False and _actions(custody) == ["uploaded"]


# ---- protection --------------------------------------------------------------


def test_outsiders_can_neither_read_nor_add_custody_records(client: TestClient) -> None:
    item = _upload(client, _case(client))
    stranger = _investigator("STR-9")
    url = f"/api/evidence/{item['id']}"
    for method, path in (("GET", "/custody"), ("POST", "/verify"), ("GET", ""), ("GET", "/file")):
        assert stranger.request(method, url + path).status_code == 404
    assert _actions(_custody(client, item["id"])) == ["uploaded"]  # refused requests leave no false handling event


def test_nobody_can_edit_custody_records_or_replace_the_file(client: TestClient) -> None:
    item = _upload(client, _case(client))
    event = _custody(client, item["id"])["events"][0]["id"]
    url = f"/api/evidence/{item['id']}"
    for method in ("POST", "PUT", "PATCH", "DELETE"):
        for path in (f"{url}/custody", f"{url}/custody/{event}", f"{url}/file", f"/api/audit/{event}", "/api/audit"):
            assert client.request(method, path, json={}).status_code in (404, 405), f"{method} {path}"
    for method in ("PUT", "DELETE"):  # PATCH corrects details only, see test_evidence_versions.py
        assert client.request(method, url, json={}).status_code == 405


def test_the_database_refuses_to_change_or_delete_entries(client: TestClient) -> None:
    item = _upload(client, _case(client))
    _verify(client, item["id"])
    before = _custody(client, item["id"])
    attacks = [
        update(AuditLog).values(actor_name="Someone else"),
        update(AuditLog).values(details={"result": "verified"}),
        update(AuditLog).values(created_at=datetime(2020, 1, 1, tzinfo=UTC)),
        delete(AuditLog),
        text("TRUNCATE audit_logs"),
    ]
    for statement in attacks:
        with _session() as db, pytest.raises(DBAPIError, match="cannot be changed or deleted"):
            db.execute(statement)
    assert _custody(client, item["id"]) == before


def test_an_archived_case_can_still_be_verified(client: TestClient) -> None:
    case_id = _solved_case(client)
    item = _upload(client, case_id)
    assert _archive(client, case_id).status_code == 200
    assert _verify(client, item["id"])["last_check"]["result"] == "verified"


def test_the_demo_case_can_still_be_reset(db_ready: None) -> None:
    from app.models import Case
    from app.seed import DEMO_CASE, seed

    seed()
    with _session() as db:
        db.add(AuditLog(actor_name="x", action="case.created", summary="another case", case_id="other"))
        db.commit()
        old = db.scalar(select(Case.id).where(Case.case_number == DEMO_CASE))
    seed(reset=True)
    with _session() as db:
        left = set(db.scalars(select(AuditLog.case_id)))
        assert old not in left and "other" in left
        # The exception covers the named case only.
        db.execute(text("SELECT set_config('kathan.demo_reset', 'some-case', true)"))
        with pytest.raises(DBAPIError):
            db.execute(delete(AuditLog).where(AuditLog.case_id == "other"))
