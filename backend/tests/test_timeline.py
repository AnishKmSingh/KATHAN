"""What the timeline page needs: lanes, short titles, and who each event belongs to."""

from fastapi.testclient import TestClient

from app.models import Claim
from app.services.timeline import _claim_title
from tests.test_case_access import _session
from tests.test_evidence_integrity import _upload

CALLS = b"timestamp,caller,callee\n2026-03-14 23:50,9000000001,+91-90000-00002\n2026-03-15 00:10,9000000009,9000000008\n"
WIFI = b"timestamp,device_id,ssid,location\n2026-03-14 23:00,dev-a,CAMPUS,Floor 2\n2026-03-14 23:05,DEV-X,CAMPUS,Floor 1\n"
CCTV = b"timestamp,camera_id,camera_location,event_description\n2026-03-14 23:10,DEV-A,Gate,Person walks past\n"
OTHER = b"timestamp,transaction_id,amount,description\n2026-03-14 23:20,T1,450,Cafe\n"
NOTES = b"timestamp,description\n2026-03-14 23:30,Door found open\n"


def _timeline(c: TestClient) -> tuple[dict, dict[str, str]]:
    case = c.post("/api/cases", json={
        "case_number": "TL-1", "title": "Timeline", "category": "Theft", "incident_date": "2026-03-14",
        "persons": [
            {"name": "Asha", "role": "witness", "phone_numbers": ["+91 90000 00001"], "device_ids": ["DEV-A"]},
            {"name": "Bala", "role": "subject", "phone_numbers": ["9000000002"]},
        ],
    }).json()
    for name, data, category in (
        ("c.csv", CALLS, "call"), ("w.csv", WIFI, "wifi"), ("v.csv", CCTV, "cctv"), ("t.csv", OTHER, "other"), ("n.csv", NOTES, "other"),
    ):
        _upload(c, case["id"], name, data, category)
    people = {p["name"]: p["id"] for p in case["persons"]}
    c.post(f"/api/cases/{case['id']}/statements", data={"title": "S", "person_id": people["Asha"], "text": "I reached home at approximately 11:00 PM."})
    statement = c.get(f"/api/cases/{case['id']}/statements").json()[0]["id"]
    assert c.post(f"/api/statements/{statement}/extract-claims").status_code == 200
    return c.get(f"/api/cases/{case['id']}/timeline").json(), people


def test_records_belong_to_people_by_number_and_device(client: TestClient) -> None:
    tl, people = _timeline(client)
    a, b = people["Asha"], people["Bala"]
    assert {p["name"] for p in tl["persons"]} == {"Asha", "Bala"}
    owners = {lane: [set(e["person_ids"]) for e in tl["events"] if e["lane"] == lane] for lane in ("call", "wifi", "cctv", "statement")}
    assert owners["call"] == [{a, b}, set()]  # both ends of a call, however the number is written
    assert owners["wifi"] == [{a}, set()]  # an unregistered device belongs to nobody
    assert owners["cctv"] == [set()]  # nor does a camera, even if its ID looks like a device
    assert owners["statement"] and all(a in o for o in owners["statement"])


def test_lanes_and_short_titles(client: TestClient) -> None:
    tl, _ = _timeline(client)
    titles = {e["lane"]: e["title"] for e in tl["events"]}
    assert titles["wifi"] == "Connected: Floor 1" and titles["cctv"] == "Person walks past"
    assert titles["transaction"] == "450: Cafe" and titles["other"] == "Door found open"
    claim = next(e for e in tl["events"] if e["kind"] == "claim")
    assert claim["source_ref"]["claim_code"] and claim["source_ref"]["event_type"] and claim["title"] in claim["label"]
    assert [e["title"] for e in tl["events"] if e["lane"] == "call"] == ["Asha → Bala", "9000000009 → 9000000008"]


def test_claim_titles_leave_out_only_a_leading_date_or_time() -> None:
    for text, title in (
        ("On Thursday, 10 December 2026, Asha was at home.", "Asha was at home."),
        ("At about 16:00 on 2026-12-10, Asha called Bala.", "Asha called Bala."),
        ("At the canteen, Asha met Bala at 16:00.", "At the canteen, Asha met Bala at 16:00."),
        ("On 10 December 2026 Asha left.", "On 10 December 2026 Asha left."),
        ("May, the cook, left at 10:00.", "May, the cook, left at 10:00."),
    ):
        assert _claim_title(text) == title


MP4 = b"\x00\x00\x00\x18ftypisom\x00\x00\x02\x00isomiso2" + b"\x00" * 4096
SIGHTINGS = b"timestamp,camera_id,camera_location,event,description,person,person_id\n2026-03-14 23:40,CAM-1,Gate,investigator_confirmed_sighting,Seen,{name},{pid}\n"


def test_untimed_claims_and_videos_are_listed_for_every_person_never_placed_at_a_guessed_time(client: TestClient) -> None:
    tl, people = _timeline(client)
    case_id = tl["case_id"]
    a, b = people["Asha"], people["Bala"]
    bala = client.get(f"/api/cases/{case_id}/statements").json()
    client.post(f"/api/cases/{case_id}/statements", data={"title": "B", "person_id": b, "text": "I went to the library. I picked up a bag."})
    sid = next(s["id"] for s in client.get(f"/api/cases/{case_id}/statements").json() if s["id"] not in {x["id"] for x in bala})
    with _session() as db:  # the test extractor only makes claims that state a time, so add one that does not
        db.add(Claim(case_id=case_id, statement_id=sid, claim_code="CL-900", speaker="Bala", original_sentence="I went to the library.",
                     normalized_claim="Bala went to the library.", subject="Bala", action="went", extraction_method="manual"))
        db.commit()
    _upload(client, case_id, "no_start.mp4", MP4, "video", camera_id="CAM-9")
    _upload(client, case_id, "with_start.mp4", MP4, "video", camera_id="CAM-1", recording_started_at="2026-03-14T23:35:00+05:30")
    _upload(client, case_id, "s.csv", SIGHTINGS.replace(b"{name}", b"Bala").replace(b"{pid}", b.encode()), "cctv")

    tl = client.get(f"/api/cases/{case_id}/timeline").json()
    # Everyone is in the person list, also Bala whose statement states no time.
    assert {p["id"] for p in tl["persons"]} == {a, b}
    untimed = [x for x in tl["excluded_without_time"] if b in x["person_ids"]]
    assert untimed and all(x["statement_id"] == sid for x in untimed)
    assert all(e["start"] for e in tl["events"]) and not any(e["id"] in {x["id"] for x in untimed} for e in tl["events"])
    # A video without a recording start is listed, not placed at its upload time.
    assert [v["label"] for v in tl["videos_without_time"]] == ["no_start.mp4"]
    video = [e for e in tl["events"] if e["lane"] == "video"]
    assert len(video) == 1 and video[0]["origin"] == "video_recording" and video[0]["start"].startswith("2026-03-14T18:05")
    assert video[0]["source_ref"]["video_item_id"] == video[0]["id"] and video[0]["person_ids"] == []
    # A sighting an investigator confirmed names its person; other camera rows still name nobody.
    cctv = {e["title"]: e["person_ids"] for e in tl["events"] if e["lane"] == "cctv"}
    assert cctv["Seen"] == [b] and cctv["Person walks past"] == []
