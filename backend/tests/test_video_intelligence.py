"""AI Video Intelligence: uploads, jobs, permissions, search, review, clips, playback and worker recovery.

These tests run without OpenCV or a model. Where results are needed, they are written to the database
directly, the way the worker writes them; tests/test_video_pipeline.py runs the real model on real video.
"""

from datetime import UTC, datetime, timedelta

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import select

from app.video.evaluate import Event, GtBox, event_metrics, iou, mot_detection_metrics
from app.video.segments import Box, SegmentBuilder

MP4 = b"\x00\x00\x00\x18ftypisom\x00\x00\x02\x00isomiso2" + b"\x00" * 4096
AVI = b"RIFF\x00\x10\x00\x00AVI LIST" + b"\x00" * 4096
MKV = b"\x1a\x45\xdf\xa3" + b"\x00" * 4096
MOV = b"\x00\x00\x00\x14ftypqt  \x00\x00\x00\x00" + b"\x00" * 4096


def _session():  # noqa: ANN202
    from app.db.session import get_sessionmaker

    return get_sessionmaker()()


def _case(client: TestClient, number: str = "VID-1") -> str:
    r = client.post("/api/cases", json={"case_number": number, "title": "Gate camera", "category": "Theft", "incident_date": "2026-03-14"})
    assert r.status_code == 201, r.text
    return r.json()["id"]


def _video(client: TestClient, case_id: str, name: str = "gate.mp4", data: bytes = MP4, **form: str):  # noqa: ANN202
    return client.post(f"/api/cases/{case_id}/evidence", data={"category": "video", **form}, files={"file": (name, data, "application/octet-stream")})


def _member(owner: TestClient, case_id: str, badge: str, role: str) -> TestClient:
    from tests.test_case_access import _investigator

    c = _investigator(badge)
    assert owner.post(f"/api/cases/{case_id}/members", json={"identifier": badge, "role": role}).status_code == 201
    return c


def _finish(job_id: str, appearances: list[tuple[int, str, float, float, float]], playback: str | None = None) -> None:
    """Write results the way the worker does: (track_id, label, start, end, max_confidence)."""
    from app.models import VideoAppearance, VideoDetection, VideoJob
    from app.services import storage
    from app.video.labels import DETECTED_CLASSES

    category = {label: cat for cat, label in DETECTED_CLASSES.values()}
    with _session() as db:
        job = db.get(VideoJob, job_id)
        for n, (track, label, start, end, conf) in enumerate(appearances, start=1):
            a = VideoAppearance(
                job_id=job.id, case_id=job.case_id, evidence_item_id=job.evidence_item_id, number=n, track_id=track,
                category=category[label], label=label, start_seconds=start, end_seconds=end, start_frame=int(start * 25),
                end_frame=int(end * 25), detection_count=3, max_confidence=conf, mean_confidence=conf - 0.1, best_frame=int(start * 25),
                best_seconds=start, best_box=[10, 20, 110, 220],
            )
            db.add(a)
            db.flush()
            rel = f"cases/{job.case_id}/video/{job.id}/{n:05d}_crop.jpg"
            storage.save_bytes(b"\xff\xd8 test jpeg", rel)
            a.crop_path = rel
            for t in (start, (start + end) / 2, end):
                db.add(VideoDetection(job_id=job.id, appearance_id=a.id, track_id=track, frame_number=int(t * 25), seconds=t,
                                      label=label, confidence=conf, x1=10, y1=20, x2=110, y2=220))
        job.status, job.stage, job.finished_at = "completed", "completed", datetime.now(UTC)
        job.hash_before_ok = job.hash_after_ok = True
        job.video_info = {"duration_seconds": 600.0, "fps": 25.0, "width": 1920, "height": 1080}
        if playback:
            storage.save_bytes(b"\x00\x00\x00\x18ftypisom playable", playback.format(case=job.case_id, job=job.id))
            job.playback_path = playback.format(case=job.case_id, job=job.id)
        db.commit()


# ---- uploads ---------------------------------------------------------------------------


@pytest.mark.parametrize(("name", "data", "mime"), [("cam.mov", MOV, "video/quicktime"), ("cam.avi", AVI, "video/x-msvideo"), ("cam.mkv", MKV, "video/x-matroska")])
def test_cctv_formats_are_accepted_and_stored_unchanged(client: TestClient, name: str, data: bytes, mime: str) -> None:
    import hashlib

    case_id = _case(client)
    r = _video(client, case_id, name, data)
    assert r.status_code == 201, r.text
    item = r.json()
    assert item["mime_type"] == mime and item["sha256"] == hashlib.sha256(data).hexdigest()
    assert client.get(f"/api/evidence/{item['id']}/file").content == data


def test_a_renamed_file_is_not_accepted_as_video(client: TestClient) -> None:
    case_id = _case(client)
    assert "not a valid AVI" in _video(client, case_id, "fake.avi", MP4).text
    assert "not a valid MKV" in _video(client, case_id, "fake.mkv", b"hello" * 100).text
    wrong = client.post(f"/api/cases/{case_id}/evidence", data={"category": "gps"}, files={"file": ("cam.avi", AVI, "video/x-msvideo")})
    assert wrong.status_code == 422 and "CCTV / video" in wrong.text


# ---- starting, permissions -------------------------------------------------------------


def test_only_analysts_and_above_start_an_analysis(client: TestClient) -> None:
    case_id = _case(client)
    video = _video(client, case_id, recording_started_at="2026-03-14T18:00:00Z").json()
    viewer = _member(client, case_id, "V-1", "viewer")
    analyst = _member(client, case_id, "A-1", "analyst")
    from tests.test_case_access import _investigator

    stranger = _investigator("S-1")

    assert viewer.post(f"/api/video/videos/{video['id']}/analyse").status_code == 403
    assert stranger.post(f"/api/video/videos/{video['id']}/analyse").status_code == 404
    r = analyst.post(f"/api/video/videos/{video['id']}/analyse", json={"sample_fps": 2})
    assert r.status_code == 201, r.text
    job = r.json()
    assert job["status"] == "queued" and job["settings"]["sample_fps"] == 2 and job["settings"]["model"] == "yolo26n.pt"
    assert job["source_sha256"] == video["sha256"] and job["percent"] is None
    again = client.post(f"/api/video/videos/{video['id']}/analyse")
    assert again.status_code == 409 and "already being analysed" in again.text

    # Everyone in the case can follow it; nobody else can see it exists.
    assert viewer.get(f"/api/video/jobs/{job['id']}").status_code == 200
    assert stranger.get(f"/api/video/jobs/{job['id']}").json() == stranger.get("/api/video/jobs/00000000-0000-0000-0000-000000000000").json()
    assert stranger.get(f"/api/video/cases/{case_id}/videos").status_code == 404
    listed = viewer.get(f"/api/video/cases/{case_id}/videos").json()
    assert [v["id"] for v in listed] == [video["id"]] and listed[0]["active_job"]["id"] == job["id"] and listed[0]["analysis"] is None

    # Cancelling a queued job takes it off the queue at once.
    assert viewer.post(f"/api/video/jobs/{job['id']}/cancel").status_code == 403
    assert analyst.post(f"/api/video/jobs/{job['id']}/cancel").json()["status"] == "cancelled"
    assert client.post(f"/api/video/videos/{video['id']}/analyse").status_code == 201

    audit = client.get(f"/api/audit?case_id={case_id}&limit=50").json()["items"]
    assert {"video.analysis_requested", "video.cancel_requested"} <= {e["action"] for e in audit}


def test_only_current_approved_video_is_analysed(client: TestClient) -> None:
    case_id = _case(client)
    csv = client.post(f"/api/cases/{case_id}/evidence", data={"category": "call"},
                      files={"file": ("c.csv", b"timestamp,phone_from,phone_to\n2026-03-14 23:00,+911,+912\n", "text/csv")}).json()
    assert client.post(f"/api/video/videos/{csv['id']}/analyse").status_code == 422
    editor = _member(client, case_id, "E-1", "editor")
    pending = _video(editor, case_id, "late.mp4").json()  # an editor's upload waits for the owner
    assert pending["approval_status"] == "pending"
    assert "approved" in client.post(f"/api/video/videos/{pending['id']}/analyse").text
    assert [v["id"] for v in client.get(f"/api/video/cases/{case_id}/videos").json()] == []


def test_progress_is_only_shown_from_measured_values() -> None:
    from app.models import VideoJob
    from app.services.video import _progress

    now = datetime.now(UTC)
    job = VideoJob(status="running", stage="detecting", frames_total=30000, frames_read=600, progress_at=now,
                   stats={"detect_started_at": (now - timedelta(seconds=10)).isoformat()})
    assert _progress(job) == (2.0, None)  # 10 s and 2 %: too early to know the speed
    job.frames_read, job.stats = 3000, {"detect_started_at": (now - timedelta(seconds=60)).isoformat()}
    assert _progress(job) == (10.0, 540)  # 3000 frames per minute, 27000 left
    job.frames_total = None
    assert _progress(job) == (None, None)  # unknown length: no percentage at all
    job.frames_total, job.stage = 30000, "preparing_playback"
    assert _progress(job) == (None, None)


# ---- search, review, clips --------------------------------------------------------------


def test_search_by_type_time_and_confidence(client: TestClient) -> None:
    case_id = _case(client)
    video = _video(client, case_id, recording_started_at="2026-03-14T18:00:00+05:30").json()
    job = client.post(f"/api/video/videos/{video['id']}/analyse").json()
    _finish(job["id"], [(1, "person", 12.0, 30.5, 0.91), (4, "car", 40.0, 52.0, 0.88), (7, "person", 95.0, 96.0, 0.42),
                        (9, "motorcycle", 300.0, 310.0, 0.77), (12, "truck", 590.0, 600.0, 0.65)])
    base = f"/api/video/jobs/{job['id']}/appearances"

    people = client.get(f"{base}?category=person").json()
    assert people["total"] == 2 and [a["track_id"] for a in people["items"]] == [1, 7]
    assert people["counts"] == {"person": 2, "car": 1, "motorcycle": 1, "truck": 1}
    first = people["items"][0]
    # Real clock time only because the recording start was entered; video offsets are kept separately.
    assert first["recorded_start"].startswith("2026-03-14T12:30:12") and first["start_seconds"] == 12.0
    assert "Tracking ID 1 only links these frames" in first["explanation"] and "00:12.0 to 00:30.5" in first["explanation"]

    assert client.get(f"{base}?category=vehicle").json()["total"] == 3
    assert [a["label"] for a in client.get(f"{base}?label=motorcycle").json()["items"]] == ["motorcycle"]
    assert client.get(f"{base}?start=35&end=100").json()["total"] == 2  # overlaps the window
    assert client.get(f"{base}?category=person&min_confidence=0.5").json()["total"] == 1
    assert client.get(f"{base}?label=spaceship").status_code == 422
    assert client.get(f"{base}?sort=confidence").json()["items"][0]["track_id"] == 1

    boxes = client.get(f"/api/video/jobs/{job['id']}/detections?start=0&end=60").json()
    assert {b["track_id"] for b in boxes} == {1, 4} and boxes[0]["box"] == [10, 20, 110, 220]
    assert client.get(f"/api/video/jobs/{job['id']}/detections?start=0&end=500").status_code == 422
    assert client.get(f"/api/video/appearances/{first['id']}/image?kind=crop").content == b"\xff\xd8 test jpeg"
    assert client.get(f"/api/video/appearances/{first['id']}/image?kind=frame").status_code == 404

    listed = client.get(f"/api/video/cases/{case_id}/videos").json()[0]
    assert listed["analysis"]["counts"]["person"] == 2 and listed["active_job"] is None


def test_review_decisions_are_kept_with_who_made_them(client: TestClient) -> None:
    case_id = _case(client)
    video = _video(client, case_id).json()
    job = client.post(f"/api/video/videos/{video['id']}/analyse").json()
    _finish(job["id"], [(3, "person", 5.0, 9.0, 0.8)])
    a = client.get(f"/api/video/jobs/{job['id']}/appearances").json()["items"][0]
    viewer = _member(client, case_id, "V-2", "viewer")
    analyst = _member(client, case_id, "A-2", "analyst")

    assert viewer.post(f"/api/video/appearances/{a['id']}/review", json={"status": "confirmed"}).status_code == 403
    r = analyst.post(f"/api/video/appearances/{a['id']}/review", json={"status": "confirmed", "note": "Matches the complainant's description"})
    assert r.json()["review_status"] == "confirmed" and r.json()["reviewed_by_name"] == "Investigator A-2"
    client.post(f"/api/video/appearances/{a['id']}/review", json={"status": "rejected", "note": "Reflection in the glass"})
    history = viewer.get(f"/api/video/appearances/{a['id']}/reviews").json()
    assert [(h["from"], h["to"], h["by"]) for h in history] == [("confirmed", "rejected", "Test Investigator"), ("unreviewed", "confirmed", "Investigator A-2")]
    assert client.get(f"/api/video/jobs/{job['id']}/appearances?review_status=rejected").json()["total"] == 1


def test_clips_are_new_files_and_downloads_are_recorded(client: TestClient) -> None:
    from app.models import AuditLog, VideoJob
    from app.services import storage

    case_id = _case(client)
    video = _video(client, case_id).json()
    job = client.post(f"/api/video/videos/{video['id']}/analyse").json()
    _finish(job["id"], [(3, "person", 2.0, 9.0, 0.8), (5, "car", 595.0, 599.0, 0.7)])
    items = client.get(f"/api/video/jobs/{job['id']}/appearances").json()["items"]

    clip = client.post(f"/api/video/appearances/{items[0]['id']}/clip", json={"before": 5, "after": 3}).json()
    assert clip["kind"] == "clip" and clip["params"]["start"] == 0.0 and clip["params"]["end"] == 12.0  # never before 0
    end = client.post(f"/api/video/appearances/{items[1]['id']}/clip", json={"before": 1, "after": 10}).json()
    assert end["params"]["end"] == 600.0  # never past the end of the video
    assert client.get(f"/api/video/jobs/{clip['id']}/clip").status_code == 404  # not made yet

    with _session() as db:
        row = db.get(VideoJob, clip["id"])
        rel = f"cases/{case_id}/video/{clip['id']}/clip.mp4"
        storage.save_bytes(b"clip bytes", rel)
        row.status, row.output_path, row.output_sha256 = "completed", rel, "abc"
        db.commit()
    r = client.get(f"/api/video/jobs/{clip['id']}/clip")
    assert r.status_code == 200 and r.content == b"clip bytes" and "_clip.mp4" in r.headers["content-disposition"]
    assert client.get(f"/api/evidence/{video['id']}/file").content == MP4  # the original is untouched
    with _session() as db:
        actions = set(db.scalars(select(AuditLog.action).where(AuditLog.case_id == case_id)))
    assert {"video.clip_requested", "video.clip_downloaded"} <= actions


def test_avi_plays_from_the_playable_copy_and_the_original_is_kept(client: TestClient) -> None:
    case_id = _case(client)
    video = _video(client, case_id, "cam.avi", AVI).json()
    token = client.post(f"/api/evidence/{video['id']}/media-link").json()["token"]
    before = client.get(f"/api/evidence/{video['id']}/media?token={token}")
    assert before.status_code == 404 and "playable copy" in before.text
    job = client.post(f"/api/video/videos/{video['id']}/analyse").json()
    _finish(job["id"], [], playback="cases/{case}/video/{job}/playable.mp4")
    after = client.get(f"/api/evidence/{video['id']}/media?token={token}")
    assert after.status_code == 200 and after.content.startswith(b"\x00\x00\x00\x18ftypisom playable")
    assert client.get(f"/api/evidence/{video['id']}/file").content == AVI
    assert client.get(f"/api/video/jobs/{job['id']}").json()["has_playable_copy"] is True


# ---- the worker's queue --------------------------------------------------------------------


def test_the_worker_claims_jobs_and_recovers_interrupted_ones(client: TestClient, monkeypatch: pytest.MonkeyPatch) -> None:
    from app.core.config import get_settings
    from app.models import VideoJob
    from app.video import worker

    case_id = _case(client)
    first = client.post(f"/api/video/videos/{_video(client, case_id, 'a.mp4').json()['id']}/analyse").json()
    second = client.post(f"/api/video/videos/{_video(client, case_id, 'b.mp4', MP4 + b'b').json()['id']}/analyse").json()

    with _session() as db:
        job = worker.claim(db, "w1")
        assert job.id == first["id"] and job.status == "running" and job.attempts == 1  # oldest first
    with _session() as db:
        assert worker.claim(db, "w2").id == second["id"]  # a second worker takes the next one
    with _session() as db:
        assert worker.claim(db, "w3") is None  # both are running, with fresh heartbeats

    with _session() as db:  # w1 died: its heartbeat is stale, so the job is taken again
        db.get(VideoJob, first["id"]).heartbeat_at = datetime.now(UTC) - timedelta(minutes=5)
        db.commit()
    with _session() as db:
        again = worker.claim(db, "w3")
        assert again.id == first["id"] and again.attempts == 2 and again.worker == "w3"

    monkeypatch.setattr(get_settings(), "video_max_attempts", 2)
    with _session() as db:
        db.get(VideoJob, first["id"]).heartbeat_at = datetime.now(UTC) - timedelta(minutes=5)
        db.commit()
    with _session() as db:
        assert worker.claim(db, "w4") is None  # third start refused
    job = client.get(f"/api/video/jobs/{first['id']}").json()
    assert job["status"] == "failed" and "interrupted 2 times" in job["error"]

    # Cancelled while its worker was down: it is not started again.
    with _session() as db:
        db.get(VideoJob, second["id"]).heartbeat_at = datetime.now(UTC) - timedelta(minutes=5)
        db.commit()
    assert client.post(f"/api/video/jobs/{second['id']}/cancel").status_code == 200
    with _session() as db:
        assert worker.claim(db, "w5") is None
    assert client.get(f"/api/video/jobs/{second['id']}").json()["status"] == "cancelled"
    audit = client.get(f"/api/audit?case_id={case_id}&limit=50").json()["items"]
    assert any(e["action"] == "video.analysis_failed" and e["actor_name"] == "KATHAN system" for e in audit)


def test_a_changed_original_is_refused(client: TestClient) -> None:
    from app.models import EvidenceItem, VideoJob
    from app.video import worker

    case_id = _case(client)
    video = _video(client, case_id).json()
    job = client.post(f"/api/video/videos/{video['id']}/analyse").json()
    with _session() as db:
        item = db.get(EvidenceItem, video["id"])
        path = __import__("app.services.storage", fromlist=["x"]).absolute_path(item.stored_path)
    path.write_bytes(MP4 + b"tampered")  # simulate the stored file changing behind KATHAN's back
    with _session() as db:
        worker.claim(db, "w1")
    worker.process(job["id"])
    out = client.get(f"/api/video/jobs/{job['id']}").json()
    assert out["status"] == "failed" and "no longer matches the SHA-256" in out["error"] and out["hash_before_ok"] is None
    with _session() as db:
        assert db.get(VideoJob, job["id"]).finished_at is not None


def test_worker_status_reports_whether_analysis_is_available(client: TestClient) -> None:
    from app.models import VideoWorkerStatus

    assert client.get("/api/video/worker").json()["online"] is False
    with _session() as db:
        now = datetime.now(UTC)
        db.add(VideoWorkerStatus(name="worker-1", started_at=now, last_seen=now, details={"device": "cpu", "model": "yolo26n.pt"}))
        db.commit()
    status = client.get("/api/video/worker").json()
    assert status["online"] is True and status["details"]["model"] == "yolo26n.pt"
    assert TestClient(__import__("app.main", fromlist=["app"]).app).get("/api/video/worker").status_code == 401


# ---- pure logic --------------------------------------------------------------------------


def test_appearances_split_when_a_track_is_unseen_too_long() -> None:
    b = SegmentBuilder(gap_seconds=2.0, frame_area=1920 * 1080)
    for t in (0.0, 0.2, 0.4, 1.4, 5.0, 5.2):  # 1.0 s gap stays one appearance, 3.6 s gap starts another
        b.add(Box(1, int(t * 25), t, "person", 0.8, (0, 0, 100, 200)))
    for t in (0.2, 0.4):
        b.add(Box(2, int(t * 25), t, "car", 0.6, (0, 0, 300, 200)))
    b.add(Box(2, 12, 0.48, "truck", 0.6, (0, 0, 300, 200)))
    b.add(Box(3, 50, 2.0, "person", 0.3, (0, 0, 10, 20)))  # a single weak detection is not kept
    segments, dropped = b.finish()
    assert [(s.track_id, s.label, s.start.seconds, s.end.seconds) for s in segments] == [
        (1, "person", 0.0, 1.4), (2, "car", 0.2, 0.48), (1, "person", 5.0, 5.2)]
    assert dropped == 1 and segments[1].category == "vehicle"


def test_the_best_thumbnail_is_confident_and_large() -> None:
    b = SegmentBuilder(2.0, 1000 * 1000)
    _, first = b.add(Box(1, 0, 0.0, "person", 0.9, (0, 0, 10, 10)))
    _, bigger = b.add(Box(1, 1, 0.2, "person", 0.7, (0, 0, 200, 400)))
    _, worse = b.add(Box(1, 2, 0.4, "person", 0.3, (0, 0, 200, 400)))
    assert first and bigger and not worse


def test_metrics_follow_their_definitions() -> None:
    assert iou((0, 0, 10, 10), (5, 0, 15, 10)) == pytest.approx(1 / 3)
    gt = {0: [GtBox(0, 1, (0, 0, 10, 10), True), GtBox(0, 2, (50, 50, 60, 60), True), GtBox(0, 3, (100, 100, 110, 110), False)],
          1: [GtBox(1, 1, (0, 0, 10, 10), True)]}
    preds = [(0, "person", 0.9, (0, 0, 10, 10)), (0, "person", 0.8, (100, 100, 110, 110)), (0, "person", 0.7, (200, 200, 210, 210)),
             (0, "car", 0.9, (50, 50, 60, 60)), (2, "person", 0.9, (0, 0, 10, 10))]
    m = mot_detection_metrics(preds, gt, analysed_frames={0, 1})
    # frame 0: 1 hit, 1 match of an ignored box (neither), 1 false positive, 1 missed; frame 1: 1 missed; frame 2 not analysed
    assert (m["true_positives"], m["false_positives"], m["missed"]) == (1, 1, 2)
    assert m["precision"] == 0.5 and m["recall"] == pytest.approx(1 / 3, abs=1e-4)

    events = [Event("person", "", 10, 20, "enters"), Event("vehicle", "car", 100, 110, "leaves"), Event("vehicle", "", 300, 305, "missed")]
    apps = [("person", "person", 19.5, 25), ("vehicle", "truck", 100, 104), ("vehicle", "car", 108, 115), ("person", "person", 400, 401)]
    e = event_metrics(apps, events, tolerance=1.0, exhaustive=True)
    assert e["found"] == 2 and e["event_recall"] == pytest.approx(0.6667) and e["details"][1]["first_reported_at"] == 108
    assert e["appearance_precision"] == pytest.approx(2 / 4) and e["unmatched_appearances"] == 2
