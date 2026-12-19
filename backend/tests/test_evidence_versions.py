"""Editing evidence details, and replacing a wrong file with a new version."""

import hashlib
from concurrent.futures import ThreadPoolExecutor

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import func, select

from app.models import EvidenceItem, EvidenceRecord
from tests.test_case_access import MP4, _filled_case, _investigator, _session
from tests.test_case_deletion import _archive
from tests.test_case_deletion import _case as _solved_case
from tests.test_evidence_integrity import CSV, _actions, _case, _custody, _path, _upload, _verify

RIGHT = b"timestamp,phone_from,phone_to\n2026-03-14 21:00,+919000000007,+919000000008\n2026-03-14 22:00,+919000000007,+919000000009\n"
GPS = b"timestamp,device_id,latitude,longitude\n2026-03-14 20:00,DEV-1,28.6,77.2\n"
REASON = "Wrong extract uploaded by mistake"


def _edit(c: TestClient, item_id: str, **fields):  # noqa: ANN003, ANN202
    return c.patch(f"/api/evidence/{item_id}", json=fields)


def _replace(c: TestClient, item_id: str, data: bytes = RIGHT, name: str = "right.csv", reason: str = REASON, confirm: str = "true", **form: str):  # noqa: ANN202
    return c.post(f"/api/evidence/{item_id}/replace", data={"reason": reason, "confirm": confirm, **form}, files={"file": (name, data)})


def _files(item_id: str) -> int:
    return len(list(_path(item_id).parent.iterdir()))


def _in_audit(c: TestClient, case_id: str, action: str) -> list[dict]:
    return c.get(f"/api/audit?case_id={case_id}&action={action}").json()["items"]


# ---- editing details ---------------------------------------------------------


def test_editing_details_never_touches_the_file(client: TestClient) -> None:
    case_id = _case(client)
    item = _upload(client, case_id)
    modified = _path(item["id"]).stat().st_mtime_ns
    r = _edit(client, item["id"], title="  Operator CDR ", source_description="From the operator", period_from="2026-03-14T00:00:00Z", period_to="2026-03-15T00:00:00Z")
    assert r.status_code == 200, r.text
    new = r.json()
    assert new["title"] == "Operator CDR" and new["source_description"] == "From the operator" and new["period_to"].startswith("2026-03-15")
    for field in ("id", "version", "is_current", "sha256", "original_filename", "file_size", "created_at", "record_count", "earliest_timestamp"):
        assert new[field] == item[field], field
    assert _path(item["id"]).read_bytes() == CSV and _path(item["id"]).stat().st_mtime_ns == modified
    assert _verify(client, item["id"])["last_check"]["result"] == "verified"


def test_an_edit_is_recorded_with_old_and_new_values(client: TestClient) -> None:
    case_id = _case(client)
    item = _upload(client, case_id)
    _edit(client, item["id"], title="New title")
    event = _custody(client, item["id"])["events"][-1]
    assert (event["action"], event["actor_name"], event["investigator_id"], event["result"]) == ("evidence.edited", "Test Investigator", "TEST-001", "updated")
    assert event["changes"] == [{"field": "title", "before": "cdr.csv", "after": "New title"}]
    (entry,) = _in_audit(client, case_id, "evidence.edited")
    assert entry["id"] == event["id"] and entry["details"]["before"] == {"title": "cdr.csv"}
    assert _edit(client, item["id"], title="New title").status_code == 200  # nothing changed, nothing recorded
    assert len(_in_audit(client, case_id, "evidence.edited")) == 1


def test_changing_the_category_reads_the_same_file_again(client: TestClient) -> None:
    item = _upload(client, _case(client), "points.csv", GPS, "call")  # filed under the wrong category
    r = _edit(client, item["id"], category="gps")
    assert r.status_code == 200, r.text
    assert r.json()["category"] == "gps" and r.json()["record_count"] == 1 and r.json()["sha256"] == item["sha256"]
    rows = client.get(f"/api/evidence/{item['id']}/records").json()["items"]
    assert [x["record_type"] for x in rows] == ["location"] and rows[0]["latitude"] == 28.6
    assert _path(item["id"]).read_bytes() == GPS


def test_rows_used_by_a_finding_are_never_re_read(client: TestClient) -> None:
    from app.models import FindingEvidence

    ids = _filled_case(client)
    with _session() as db:
        if not db.scalar(select(FindingEvidence.id)):
            db.add(FindingEvidence(finding_id=ids["finding_id"], evidence_record_id=ids["record_id"], role="primary"))
            db.commit()
    r = _edit(client, ids["item_id"], category="gps", title="Not saved either")
    assert r.status_code == 409 and "Replace File" in r.json()["detail"]
    assert client.get(f"/api/records/{ids['record_id']}").status_code == 200
    assert client.get(f"/api/evidence/{ids['item_id']}").json()["title"] != "Not saved either"


@pytest.mark.parametrize(
    "fields",
    [
        {"title": " "}, {"title": "x" * 256}, {"title": None}, {"category": "nonsense"}, {"category": "video"}, {"camera_id": "CAM-1"},
        {"period_from": "2026-03-15T00:00:00Z", "period_to": "2026-03-14T00:00:00Z"},
        {"sha256": "0" * 64}, {"original_filename": "other.csv"}, {"version": 5}, {"is_current": False},
    ],
)
def test_invalid_edits_change_nothing(client: TestClient, fields: dict) -> None:
    case_id = _case(client)
    item = _upload(client, case_id)
    assert _edit(client, item["id"], **fields).status_code == 422
    assert client.get(f"/api/evidence/{item['id']}").json() == item
    assert _in_audit(client, case_id, "evidence.edited") == []


def test_video_details_can_be_corrected(client: TestClient) -> None:
    item = _upload(client, _case(client), "gate.mp4", MP4, "video")
    r = _edit(client, item["id"], camera_id="CAM-12", recording_started_at="2026-03-14T18:20:00Z")
    assert r.status_code == 200 and r.json()["camera_id"] == "CAM-12" and r.json()["recording_started_at"].startswith("2026-03-14T18:20")


# ---- replacing the file ------------------------------------------------------


def test_the_complete_correction_workflow(client: TestClient) -> None:
    case_id = _case(client)
    old = _upload(client, case_id, source_description="Operator extract")
    _verify(client, old["id"])
    r = _replace(client, old["id"])
    assert r.status_code == 201, r.text
    new = r.json()

    # The new version: own hash, own records, same evidence code.
    assert new["id"] != old["id"] and new["evidence_code"] == old["evidence_code"]
    assert (old["version"], new["version"], new["is_current"]) == (1, 2, True)
    assert new["sha256"] == hashlib.sha256(RIGHT).hexdigest() and new["record_count"] == 2
    assert new["title"] == "right.csv" and new["source_description"] == "Operator extract"
    assert _path(new["id"]).read_bytes() == RIGHT

    # The replaced version is complete: details, file, records, download and integrity check.
    kept = client.get(f"/api/evidence/{old['id']}").json()
    assert kept == {**old, "is_current": False}
    assert client.get(f"/api/evidence/{old['id']}/file").content == CSV
    assert client.get(f"/api/evidence/{old['id']}/records").json()["total"] == 1
    assert _verify(client, old["id"])["last_check"]["result"] == "verified"

    # Separate integrity records: the check of version 1 says nothing about version 2.
    assert _custody(client, new["id"])["last_check"] is None
    _path(old["id"]).write_bytes(b"tampered")
    assert _verify(client, old["id"])["last_check"]["result"] == "mismatch"
    assert _verify(client, new["id"])["last_check"]["result"] == "verified"

    versions = client.get(f"/api/evidence/{new['id']}/versions").json()
    assert versions == client.get(f"/api/evidence/{old['id']}/versions").json()
    assert [(v["version"], v["is_current"], v["sha256"], v["original_filename"]) for v in versions] == [
        (2, True, new["sha256"], "right.csv"), (1, False, old["sha256"], "cdr.csv"),
    ]
    assert versions[1]["replaced_by_name"] == "Test Investigator" and versions[1]["replaced_reason"] == REASON and versions[1]["replaced_at"]
    assert versions[0]["replaced_at"] is None


def test_a_replacement_is_recorded_for_both_versions(client: TestClient) -> None:
    case_id = _case(client)
    analyst = _investigator("AN-1")
    client.post(f"/api/cases/{case_id}/members", json={"identifier": "AN-1", "role": "analyst"})
    old = _upload(client, case_id)
    new = _replace(analyst, old["id"]).json()
    before, after = _custody(client, old["id"]), _custody(client, new["id"])
    assert _actions(before) == ["uploaded", "superseded"] and _actions(after) == ["uploaded"]
    for event in (before["events"][-1], after["events"][0]):
        assert (event["actor_name"], event["investigator_id"], event["reason"]) == ("Investigator AN-1", "AN-1", REASON)
    entry = _in_audit(client, case_id, "evidence.superseded")[0]
    assert entry["details"]["replaced_by"] == new["id"] and entry["details"]["sha256"] == old["sha256"] and REASON in entry["summary"]
    uploaded = _in_audit(client, case_id, "evidence.uploaded")[0]
    assert uploaded["details"]["replaces"] == old["id"] and uploaded["details"]["sha256"] == new["sha256"]


@pytest.mark.parametrize(
    ("change", "text"),
    [
        ({"confirm": "false"}, "superseded"),
        ({"reason": "  "}, "reason"),
        ({"data": CSV}, "same file"),
        ({"name": "bad.exe"}, "not supported"),
        ({"name": "clip.mp4", "data": MP4}, "CCTV / video"),
        ({"data": b""}, "empty"),
    ],
)
def test_a_refused_replacement_changes_nothing(client: TestClient, change: dict, text: str) -> None:
    case_id = _case(client)
    old = _upload(client, case_id)
    r = _replace(client, old["id"], **change)
    assert r.status_code == 422 and text in r.json()["detail"], r.text
    assert client.get(f"/api/cases/{case_id}/evidence").json() == [{k: v for k, v in old.items() if k != "text_preview"}]
    assert _files(old["id"]) == 1 and "superseded" not in _actions(_custody(client, old["id"]))


def test_the_same_file_may_move_to_another_category(client: TestClient) -> None:
    old = _upload(client, _case(client), "points.csv", GPS, "call")
    r = _replace(client, old["id"], data=GPS, name="points.csv", category="gps")
    assert r.status_code == 201 and r.json()["sha256"] == old["sha256"] and r.json()["category"] == "gps"


def test_a_table_can_be_replaced_by_a_video(client: TestClient) -> None:
    old = _upload(client, _case(client))
    new = _replace(client, old["id"], data=MP4, name="gate.mp4", category="video")
    assert new.status_code == 201 and new.json()["category"] == "video" and new.json()["record_count"] == 0


def test_a_replaced_version_is_read_only(client: TestClient) -> None:
    old = _upload(client, _case(client))
    new = _replace(client, old["id"]).json()
    assert _edit(client, old["id"], title="x").status_code == 409
    assert _replace(client, old["id"], data=GPS).status_code == 409
    third = _replace(client, new["id"], data=GPS, category="gps").json()
    assert third["version"] == 3 and third["evidence_code"] == old["evidence_code"]
    assert _files(old["id"]) == 3


def test_two_replacements_at_the_same_moment_make_one_new_version(client: TestClient) -> None:
    old = _upload(client, _case(client))
    with ThreadPoolExecutor(2) as pool:
        codes = sorted(r.status_code for r in pool.map(lambda d: _replace(client, old["id"], data=d), (RIGHT, RIGHT + b"2026-03-14 23:30,+911,+912\n")))
    assert codes == [201, 409]
    assert [v["version"] for v in client.get(f"/api/evidence/{old['id']}/versions").json()] == [2, 1] and _files(old["id"]) == 2


def test_the_next_upload_gets_a_new_code(client: TestClient) -> None:
    case_id = _case(client)
    _replace(client, _upload(client, case_id)["id"])
    assert _upload(client, case_id, "points.csv", GPS, "gps")["evidence_code"] == "EV-002"


# ---- the rest of the case uses the current version -----------------------------


def test_everything_uses_only_the_current_version(client: TestClient) -> None:
    case_id = _case(client)
    old = _upload(client, case_id)
    new = _replace(client, old["id"]).json()
    for url in (f"/api/cases/{case_id}/evidence", "/api/evidence", "/api/evidence?q=EV-001"):
        assert [i["id"] for i in client.get(url).json()] == [new["id"]], url
    assert client.get("/api/evidence?q=cdr.csv").json() == []
    stats = client.get(f"/api/cases/{case_id}").json()["stats"]
    assert (stats["evidence_items"], stats["evidence_records"]) == (1, 2)
    dashboard = client.get("/api/dashboard").json()
    assert (dashboard["metrics"]["evidence_items"], dashboard["metrics"]["evidence_records"]) == (1, 2)
    assert dashboard["evidence_distribution"]["call"] == 1
    events = [e for e in client.get(f"/api/cases/{case_id}/timeline").json()["events"] if e["kind"] == "record"]
    assert len(events) == 2 and all(e["source_label"].startswith("EV-001 v2 · right.csv") for e in events)


def test_old_findings_keep_their_source_and_a_new_analysis_uses_the_new_file(client: TestClient) -> None:
    from app.models import FindingEvidence

    ids = _filled_case(client)
    cid = ids["case_id"]
    with _session() as db:
        db.add(FindingEvidence(finding_id=ids["finding_id"], evidence_record_id=ids["record_id"], role="supporting"))
        db.commit()
    assert _replace(client, ids["item_id"]).status_code == 201
    finding = client.get(f"/api/findings/{ids['finding_id']}").json()
    assert "EV-001 v1 (replaced)" in {e["record"]["evidence_code"] for e in finding["evidence"]}
    assert client.get(f"/api/cases/{cid}/network").status_code == 200
    assert client.post(f"/api/cases/{cid}/reports").status_code == 201

    run = client.post(f"/api/cases/{cid}/analysis/run", json={}).json()
    assert run["run"]["records_considered"] == 2
    with _session() as db:
        replaced_rows = db.scalar(select(func.count(EvidenceRecord.id)).join(EvidenceItem).where(EvidenceItem.id == ids["item_id"]))
        assert replaced_rows > 2
    assert "replaced" not in str([f["evidence"] for f in run["findings"]])


def test_a_replaced_video_still_plays_and_keeps_its_events(client: TestClient) -> None:
    from tests.test_video_evidence import _events_csv

    case_id = _case(client)
    _events_csv(client, case_id)
    old = _upload(client, case_id, "gate_camera.mp4", MP4, "video", recording_started_at="2026-03-14T18:20:00Z")
    new = _replace(client, old["id"], data=MP4 + b"right", name="gate_camera.mp4").json()
    assert new["recording_started_at"] is None  # described the wrong recording
    for item in (old, new):
        token = client.post(f"/api/evidence/{item['id']}/media-link").json()["token"]
        assert client.get(f"/api/evidence/{item['id']}/media", params={"token": token}).status_code == 200
        assert len(client.get(f"/api/evidence/{item['id']}/video-events").json()) == 3


# ---- permissions -------------------------------------------------------------


def test_who_may_correct_and_who_may_look(client: TestClient) -> None:
    case_id = _case(client)
    old = _upload(client, case_id)
    viewer, stranger = _investigator("VW-1"), _investigator("ST-1")
    client.post(f"/api/cases/{case_id}/members", json={"identifier": "VW-1", "role": "viewer"})
    assert _edit(viewer, old["id"], title="x").status_code == 403 and _replace(viewer, old["id"]).status_code == 403
    assert _edit(stranger, old["id"], title="x").status_code == 404 and _replace(stranger, old["id"]).status_code == 404
    assert _files(old["id"]) == 1
    _replace(client, old["id"])
    for path in ("", "/file", "/versions", "/custody"):
        assert viewer.get(f"/api/evidence/{old['id']}{path}").status_code == 200
        assert stranger.get(f"/api/evidence/{old['id']}{path}").status_code == 404


def test_an_archived_case_cannot_be_corrected(client: TestClient) -> None:
    case_id = _solved_case(client)
    item = _upload(client, case_id)
    assert _archive(client, case_id).status_code == 200
    assert _edit(client, item["id"], title="x").status_code == 409 and _replace(client, item["id"]).status_code == 409
    assert client.get(f"/api/evidence/{item['id']}/versions").status_code == 200
