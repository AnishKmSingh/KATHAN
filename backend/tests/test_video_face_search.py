"""Find in CCTV (faces), stages 2 and 3: ranked possible moments, investigator reviews, the confirmed-sightings
evidence item and the correlation rule that compares confirmed sightings with a person's claims.

No OpenCV needed: face vectors are written to the database the way the worker writes them.
"""

import numpy as np
from fastapi.testclient import TestClient
from sqlalchemy import select

from tests.test_video_intelligence import MP4, _member, _session

START = "2018-05-14T10:35:00Z"  # 16:05:00 in Asia/Kolkata


def _unit(*values: float) -> np.ndarray:
    v = np.zeros(128, np.float32)
    v[: len(values)] = values
    return v / np.linalg.norm(v)


def _setup(client: TestClient, number: str = "FACE-1", recording_start: str | None = START) -> dict:
    """A case with two people, a lab, and one analysed + face-indexed video of three tracked people."""
    from app.models import PersonFaceReference, VideoAppearance, VideoFace, VideoFaceTrack, VideoJob
    from app.db.base import utcnow
    from tests.test_video_intelligence import _finish

    case = client.post("/api/cases", json={
        "case_number": number, "title": "Missing laptop", "category": "Theft", "incident_date": "2018-05-14", "timezone": "Asia/Kolkata",
        "persons": [{"name": "Vivek Rana", "role": "person_of_interest"}, {"name": "Kavya Nair", "role": "witness"}],
    }).json()
    people = {p["name"]: p["id"] for p in case["persons"]}
    assert client.post(f"/api/cases/{case['id']}/locations", json={"name": "Computer Lab B-12", "kind": "place",
                                                                   "keywords": ["lab", "lab b-12", "computer lab"]}).status_code == 201
    form = {"category": "video", "camera_id": "CAM-G508", "camera_location": "Computer Lab B-12"}
    if recording_start:
        form["recording_started_at"] = recording_start
    video = client.post(f"/api/cases/{case['id']}/evidence", data=form, files={"file": ("G508.mp4", MP4 + number.encode(), "video/mp4")}).json()
    analysis = client.post(f"/api/video/videos/{video['id']}/analyse").json()
    # Track 1: 0-98 s (looks like Vivek), track 2: 120-300 s (someone else), track 3: 400-420 s (faces too small)
    _finish(analysis["id"], [(1, "person", 0.0, 98.0, 0.9), (2, "person", 120.0, 300.0, 0.9), (3, "person", 400.0, 420.0, 0.8)])
    ref = _unit(1, 0.1)
    with _session() as db:
        a = {x.track_id: x for x in db.scalars(select(VideoAppearance).where(VideoAppearance.job_id == analysis["id"]))}
        job = db.get(VideoJob, analysis["id"])
        job.video_info = {"duration_seconds": 900.0, "fps": 30.0, "width": 1920, "height": 1072}
        faces = VideoJob(case_id=case["id"], evidence_item_id=video["id"], kind="faces", status="completed", stage="completed",
                         source_sha256=video["sha256"], settings={}, params={"analysis_job_id": analysis["id"]}, stats={})
        db.add(faces)
        db.flush()
        for track, vectors in ((1, [_unit(1, 0.3), _unit(1, 0.9)]), (2, [_unit(0.1, 1), _unit(0, 1, 0.2)])):
            db.add(VideoFaceTrack(job_id=faces.id, appearance_id=a[track].id, frames_checked=20, faces_found=10, faces_too_small=0,
                                  faces_kept=len(vectors), largest_face_px=40))
            for i, v in enumerate(vectors):
                db.add(VideoFace(job_id=faces.id, appearance_id=a[track].id, frame_number=i * 30, seconds=a[track].start_seconds + i,
                                 box=[0, 0, 40, 40], width_px=40, detector_score=0.9, frontal=0.9, sharpness=100, quality=0.8,
                                 model="sface_2021dec", vector=v.tobytes(), crop_path=None))
        db.add(VideoFaceTrack(job_id=faces.id, appearance_id=a[3].id, frames_checked=8, faces_found=3, faces_too_small=3, faces_kept=0, largest_face_px=18))
        db.add(PersonFaceReference(case_id=case["id"], person_id=people["Vivek Rana"], photo_sha256="x" * 64, status="ready",
                                   vector=ref.tobytes(), model="sface_2021dec", face_width_px=42, faces_in_photo=1, processed_at=utcnow()))
        db.commit()
        ids = {t: x.id for t, x in a.items()}
    return {"case_id": case["id"], "people": people, "video": video, "analysis": analysis["id"], "tracks": ids}


def test_find_in_cctv_ranks_moments_and_never_hides_weak_ones(client: TestClient) -> None:
    s = _setup(client)
    vivek = s["people"]["Vivek Rana"]
    r = client.get(f"/api/video/persons/{vivek}/faces")
    assert r.status_code == 200, r.text
    out = r.json()
    assert out["notice"] == "Possible match only. Requires investigator confirmation." and out["threshold"] == 0.363
    assert out["reference"]["status"] == "ready"
    moments = out["moments"]
    assert [m["appearance_id"] for m in moments] == [s["tracks"][1], s["tracks"][2]]  # best first; the weak one is still listed
    assert moments[0]["strength"] == "possible" and moments[0]["score"] > 0.9 and moments[0]["faces_used"] == 2
    assert moments[1]["strength"] == "weak" and moments[1]["score"] < 0.363
    assert moments[0]["recorded_start"].startswith("2018-05-14T10:35:00") and moments[0]["camera_id"] == "CAM-G508"
    [no_face] = out["no_usable_face"]
    assert no_face["appearance_id"] == s["tracks"][3] and "narrower than 24 px" in no_face["reason"]
    assert out["videos"][0]["status"] == "ready" and out["videos"][0]["tracks_without_face"] == 1
    assert "Vivek" not in str([m.get("label") for m in moments])  # nothing is named

    # A person without a photograph: nothing is compared, and the panel says why.
    kavya = client.get(f"/api/video/persons/{s['people']['Kavya Nair']}/faces").json()
    assert kavya["reference"] is None and kavya["moments"] == []

    audit = client.get(f"/api/audit?case_id={s['case_id']}&limit=50").json()["items"]
    assert any(e["action"] == "video.face_search" for e in audit)


def test_only_the_cases_own_videos_and_members_are_involved(client: TestClient) -> None:
    s = _setup(client)
    other = _setup(client, "FACE-2")
    vivek = s["people"]["Vivek Rana"]
    out = client.get(f"/api/video/persons/{vivek}/faces").json()
    assert {m["evidence_id"] for m in out["moments"]} == {s["video"]["id"]}  # never the other case's video
    assert other["video"]["id"] not in str(out)

    viewer = _member(client, s["case_id"], "FV-1", "viewer")
    assert viewer.get(f"/api/video/persons/{vivek}/faces").status_code == 200
    assert viewer.post(f"/api/video/persons/{vivek}/faces/review", json={"appearance_id": s["tracks"][1], "status": "confirmed"}).status_code == 403
    from tests.test_case_access import _investigator

    outsider = _investigator("FO-1")
    assert outsider.get(f"/api/video/persons/{vivek}/faces").status_code == 404
    with _session() as db:
        from app.models import VideoFace

        face_id = db.scalar(select(VideoFace.id).where(VideoFace.appearance_id == s["tracks"][1]))
    assert outsider.get(f"/api/video/faces/{face_id}/image").status_code == 404
    # A tracked person from another case cannot be reviewed against this case's person.
    r = client.post(f"/api/video/persons/{vivek}/faces/review", json={"appearance_id": other["tracks"][1], "status": "confirmed"})
    assert r.status_code == 404


def test_confirmations_become_a_versioned_sightings_evidence_item(client: TestClient) -> None:
    from app.models import EvidenceItem, EvidenceRecord

    s = _setup(client)
    vivek, kavya = s["people"]["Vivek Rana"], s["people"]["Kavya Nair"]
    r = client.post(f"/api/video/persons/{vivek}/faces/review", json={"appearance_id": s["tracks"][2], "status": "rejected", "note": "Different hair"})
    assert r.status_code == 200 and r.json()["sightings_evidence"] is None  # a rejection makes no evidence

    r = client.post(f"/api/video/persons/{vivek}/faces/review",
                    json={"appearance_id": s["tracks"][1], "status": "confirmed", "note": "Same jacket and face", "score": 0.93})
    assert r.status_code == 200, r.text
    first = r.json()["sightings_evidence"]
    assert first["version"] == 1 and first["records"] == 1 and len(first["sha256"]) == 64
    with _session() as db:
        [rec] = db.scalars(select(EvidenceRecord).where(EvidenceRecord.evidence_item_id == first["evidence_id"])).all()
        item = db.get(EvidenceItem, first["evidence_id"])
        assert rec.record_type == "cctv" and rec.person_id == vivek and rec.device_id == "CAM-G508" and rec.location_label == "Computer Lab B-12"
        assert rec.timestamp.isoformat().startswith("2018-05-14T10:35:00") and rec.raw["end_timestamp"].startswith("2018-05-14T16:06:38")
        assert item.category == "cctv" and item.approval_status == "approved" and item.title == "Investigator-confirmed CCTV sightings"
    # The review is shown with who made it.
    m = client.get(f"/api/video/persons/{vivek}/faces").json()["moments"][0]
    assert m["review"]["status"] == "confirmed" and m["review"]["reviewed_by_name"] == "Test Investigator"

    r = client.post(f"/api/video/persons/{kavya}/faces/review", json={"appearance_id": s["tracks"][2], "status": "confirmed"})
    second = r.json()["sightings_evidence"]
    assert second["evidence_code"] == first["evidence_code"] and second["version"] == 2 and second["records"] == 2
    assert second["sha256"] != first["sha256"]

    r = client.post(f"/api/video/persons/{vivek}/faces/review", json={"appearance_id": s["tracks"][1], "status": "unreviewed"})
    third = r.json()["sightings_evidence"]
    assert third["version"] == 3 and third["records"] == 1
    versions = client.get(f"/api/evidence/{third['evidence_id']}/versions").json()
    assert [v["version"] for v in versions] == [3, 2, 1] and [v["is_current"] for v in versions] == [True, False, False]
    actions = [e["action"] for e in client.get(f"/api/audit?case_id={s['case_id']}&limit=100").json()["items"]]
    assert actions.count("video.face_reviewed") == 4 and "evidence.superseded" in actions


def test_a_sighting_needs_the_videos_recording_start(client: TestClient) -> None:
    s = _setup(client, recording_start=None)
    r = client.post(f"/api/video/persons/{s['people']['Vivek Rana']}/faces/review", json={"appearance_id": s["tracks"][1], "status": "confirmed"})
    assert r.status_code == 422 and "recording start time" in r.text


def _statement(client: TestClient, case_id: str, person_id: str, text: str) -> None:
    sid = client.post(f"/api/cases/{case_id}/statements", data={"title": "Statement", "person_id": person_id, "text": text,
                                                                 "statement_date": "2018-05-14"}).json()["id"]
    assert client.post(f"/api/statements/{sid}/extract-claims").status_code == 200


def test_the_correlation_engine_compares_confirmed_sightings_with_claims(client: TestClient) -> None:
    s = _setup(client)
    vivek, kavya = s["people"]["Vivek Rana"], s["people"]["Kavya Nair"]
    _statement(client, s["case_id"], vivek, "I left the lab at about 16:03 and went straight to the car park.")
    _statement(client, s["case_id"], kavya, "I was in the lab at about 16:12 with the others.")
    assert client.post(f"/api/video/persons/{vivek}/faces/review", json={"appearance_id": s["tracks"][1], "status": "confirmed"}).status_code == 200

    findings = client.post(f"/api/cases/{s['case_id']}/analysis/run", json={}).json()["findings"]
    by_person = {f["claim"]["original_sentence"][:12]: f for f in findings}
    left = by_person["I left the l"]
    assert left["status"] == "potential_contradiction" and left["rule_id"] == "CCTV-SIGHTING-DEPARTURE", left
    assert "16:06:38" in left["explanation"] and any(e["role"] == "primary" and e["record"]["record_type"] == "cctv" for e in left["evidence"])
    assert any("not an automatic identification" in lim for lim in left["limitations"])
    text = (left["title"] + left["explanation"]).lower()
    assert "guilty" not in text and "lied" not in text

    # Kavya was never confirmed on camera, while the footage covers the lab at that time: never a contradiction.
    seen = by_person["I was in the"]
    assert seen["status"] == "insufficient_evidence" and seen["rule_id"] == "CCTV-SIGHTING-PRESENCE"
    assert "not seen on this camera; this does not show where the person was" in seen["explanation"]

    # Withdrawing the confirmation removes the contradiction on the next run.
    client.post(f"/api/video/persons/{vivek}/faces/review", json={"appearance_id": s["tracks"][1], "status": "rejected"})
    again = {f["claim"]["original_sentence"][:12]: f for f in client.post(f"/api/cases/{s['case_id']}/analysis/run", json={}).json()["findings"]}
    assert again["I left the l"]["status"] != "potential_contradiction"


def test_a_confirmed_sighting_fits_a_claimed_presence(client: TestClient) -> None:
    s = _setup(client)
    vivek = s["people"]["Vivek Rana"]
    _statement(client, s["case_id"], vivek, "I was in the lab at about 16:06 using my phone.")
    client.post(f"/api/video/persons/{vivek}/faces/review", json={"appearance_id": s["tracks"][1], "status": "confirmed"})
    [f] = client.post(f"/api/cases/{s['case_id']}/analysis/run", json={}).json()["findings"]
    assert f["status"] == "consistent" and f["rule_id"] == "CCTV-SIGHTING-PRESENCE"


# ---- "Play from the inconsistency": where in the video a CCTV finding can be seen ---------------------------


def _moment(finding: dict) -> dict | None:
    return next((a["video_moment"] for a in finding["matching_attributes"] if a.get("video_moment")), None)


def _run(client: TestClient, case_id: str) -> dict[str, dict]:
    findings = client.post(f"/api/cases/{case_id}/analysis/run", json={}).json()["findings"]
    return {f["claim"]["original_sentence"]: f for f in findings}


def test_a_departure_finding_plays_from_the_first_moment_seen_after_the_claimed_time(client: TestClient) -> None:
    s = _setup(client)
    vivek = s["people"]["Vivek Rana"]
    _statement(client, s["case_id"], vivek, "I left the lab at about 16:03 and went straight to the car park.")
    client.post(f"/api/video/persons/{vivek}/faces/review", json={"appearance_id": s["tracks"][1], "status": "confirmed"})
    [f] = _run(client, s["case_id"]).values()
    assert f["status"] == "potential_contradiction"
    m = _moment(f)
    # The recording starts (16:05:00) after the claimed departure (16:03), so it plays from the recording start.
    assert m["evidence_item_id"] == s["video"]["id"] and m["evidence_code"] == s["video"]["evidence_code"] and m["camera_id"] == "CAM-G508"
    assert m["play_from_seconds"] == 0 and m["play_from_label"] == "16:05:00" and m["play_from_at"].startswith("2018-05-14T10:35:00")
    assert m["last_seen_seconds"] == 98 and m["last_seen_label"] == "16:06:38"
    assert m["summary"].startswith("Seen on CAM-G508 from 16:05:00 to 16:06:38 (video 00:00 – 01:38). Claimed: left ")
    assert "16:03" in m["summary"]
    text = (f["title"] + f["explanation"] + m["summary"]).lower()
    assert not any(word in text for word in ("guilty", "lied", "suspect"))


def test_a_departure_inside_the_recording_plays_from_the_claimed_time_plus_the_clock_allowance(client: TestClient) -> None:
    s = _setup(client)
    vivek = s["people"]["Vivek Rana"]
    _statement(client, s["case_id"], vivek, "I left the lab at about 16:05 and went straight to the car park.")
    client.post(f"/api/video/persons/{vivek}/faces/review", json={"appearance_id": s["tracks"][1], "status": "confirmed"})
    [f] = _run(client, s["case_id"]).values()
    m = _moment(f)
    assert f["status"] == "potential_contradiction" and m["play_from_seconds"] == 60 and m["play_from_label"] == "16:06:00"


def test_an_absence_finding_plays_from_the_start_of_the_overlap(client: TestClient) -> None:
    from datetime import UTC, datetime

    from app.models import Claim

    s = _setup(client)
    kavya = s["people"]["Kavya Nair"]
    _statement(client, s["case_id"], kavya, "I was in the lab at about 16:12 with the others.")
    with _session() as db:  # the investigator corrected the claim: away from the lab 16:08-16:12
        claim = db.scalar(select(Claim).where(Claim.case_id == s["case_id"]))
        claim.event_type, claim.polarity, claim.time_precision = "absence", "affirmed", "range"
        claim.time_start, claim.time_end = datetime(2018, 5, 14, 10, 38, tzinfo=UTC), datetime(2018, 5, 14, 10, 42, tzinfo=UTC)
        db.commit()
    # Track 2 runs 120-300 s = 16:07:00-16:10:00 and is confirmed as Kavya.
    client.post(f"/api/video/persons/{kavya}/faces/review", json={"appearance_id": s["tracks"][2], "status": "confirmed"})
    [f] = _run(client, s["case_id"]).values()
    assert f["status"] == "potential_contradiction" and f["rule_id"] == "CCTV-SIGHTING-ABSENCE"
    m = _moment(f)
    assert m["play_from_seconds"] == 180 and m["play_from_label"] == "16:08:00"  # 16:08 = start of the overlap
    assert m["seen_from_label"] == "16:07:00" and m["last_seen_label"] == "16:10:00"


def test_no_confirmed_sighting_means_no_play_data(client: TestClient) -> None:
    s = _setup(client)
    _statement(client, s["case_id"], s["people"]["Kavya Nair"], "I was in the lab at about 16:12 with the others.")
    [f] = _run(client, s["case_id"]).values()
    assert f["status"] == "insufficient_evidence" and _moment(f) is None
    assert all(a["attribute"] != "Video moment" for a in f["matching_attributes"])


def test_find_in_cctv_keeps_using_the_completed_analysis_during_a_rerun(client: TestClient) -> None:
    s = _setup(client)
    vivek = s["people"]["Vivek Rana"]
    rerun = client.post(f"/api/video/videos/{s['video']['id']}/analyse")
    assert rerun.status_code == 201  # queued
    out = client.get(f"/api/video/persons/{vivek}/faces").json()
    assert out["videos"][0]["status"] == "ready" and "newer analysis" in out["videos"][0]["message"]
    assert out["moments"][0]["appearance_id"] == s["tracks"][1]
    assert client.post(f"/api/video/jobs/{rerun.json()['id']}/cancel").status_code == 200  # cancelled: still the same results
    again = client.get(f"/api/video/persons/{vivek}/faces").json()
    assert again["videos"][0]["status"] == "ready" and again["videos"][0]["message"] is None and len(again["moments"]) == 2


def test_the_player_gets_the_matched_persons_boxes_to_outline_them(client: TestClient) -> None:
    from app.models import VideoFace
    from tests.test_case_access import _investigator

    s = _setup(client, "FACE-BOX")
    vivek = s["people"]["Vivek Rana"]
    best = client.get(f"/api/video/persons/{vivek}/faces").json()["moments"][0]
    track = client.get(f"/api/video/appearances/{best['appearance_id']}/track", params={"face_id": best["face_id"]}).json()
    assert track["appearance_id"] == best["appearance_id"] and track["width"] == 1920 and track["height"] == 1072
    seconds = [b["seconds"] for b in track["boxes"]]
    assert seconds and seconds == sorted(seconds) and all(len(b["box"]) == 4 for b in track["boxes"])
    assert track["start_seconds"] <= seconds[0] and seconds[-1] <= track["end_seconds"] and track["tolerance"] > 0
    assert track["face"] and track["face"]["box"] == [0, 0, 40, 40]
    # A face of another tracked person is never drawn on this one.
    with _session() as db:
        other_face = db.scalar(select(VideoFace.id).where(VideoFace.appearance_id != best["appearance_id"], VideoFace.job_id.is_not(None)))
    assert client.get(f"/api/video/appearances/{best['appearance_id']}/track", params={"face_id": other_face}).json()["face"] is None
    assert _member(client, s["case_id"], "FB-V", "viewer").get(f"/api/video/appearances/{best['appearance_id']}/track").status_code == 200
    assert _investigator("FB-O").get(f"/api/video/appearances/{best['appearance_id']}/track").status_code == 404
