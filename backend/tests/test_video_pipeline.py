"""The real pipeline on real footage: YOLO + ByteTrack, the worker, playable copies and clips.

Runs only in the video-worker image (OpenCV, PyTorch, Ultralytics, FFmpeg) with the model weights and a
test video available; skipped elsewhere. Test footage is never evidence: it is uploaded into the separate
test database and temporary storage that conftest.py sets up.

    docker compose run --rm -v "$PWD/video_testdata:/data:ro" -e VIDEO_TEST_VIDEO=/data/public/person-bicycle-car-detection.mp4 \
        video-worker python -m pytest -q tests/test_video_pipeline.py
"""

import json
import os
import shutil
import subprocess
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

cv2 = pytest.importorskip("cv2")
pytest.importorskip("ultralytics")

VIDEO = Path(os.environ.get("VIDEO_TEST_VIDEO", "/data/public/person-bicycle-car-detection.mp4"))


@pytest.fixture(scope="module")
def weights() -> Path:
    from app.core.config import get_settings

    path = get_settings().video_models_dir / get_settings().video_model
    if not path.is_file() or not VIDEO.is_file() or not shutil.which("ffmpeg"):
        pytest.skip(f"Needs {path}, {VIDEO} and FFmpeg")
    return path


def _run_worker_once() -> None:
    from app.db.session import get_sessionmaker
    from app.video import worker

    with get_sessionmaker()() as db:
        job = worker.claim(db, "test-worker")
    assert job is not None
    worker.process(job.id)


def _upload(client: TestClient, case_id: str, path: Path, **form: str) -> dict:
    r = client.post(f"/api/cases/{case_id}/evidence", data={"category": "video", **form}, files={"file": (path.name, path.read_bytes(), "video/mp4")})
    assert r.status_code == 201, r.text
    return r.json()


def _case(client: TestClient) -> str:
    return client.post("/api/cases", json={"case_number": "CCTV-1", "title": "Pipeline", "category": "Theft", "incident_date": "2026-03-14"}).json()["id"]


def test_pipeline_finds_people_and_vehicles_with_frame_accurate_times(weights: Path) -> None:
    from app.video import media
    from app.video.detector import YoloByteTrack
    from app.video.pipeline import Settings, analyse

    info = media.probe(VIDEO)
    tracker = YoloByteTrack(weights, image_size=640, confidence=0.1, track_frames=15)
    result = analyse(VIDEO, tracker, Settings(sample_fps=5), fps_hint=info["fps"], frames_total=info["frame_count"], keep_boxes=True)
    labels = {s.label for s in result.segments}
    assert "person" in labels and "car" in labels, labels
    assert result.stats["frames_read"] == info["frame_count"]
    for box in result.boxes:
        # Constant frame rate: the frame's own timestamp equals frame number / fps (within one frame).
        assert abs(box.seconds - box.frame_number / info["fps"]) < 1 / info["fps"] + 1e-6
        x1, y1, x2, y2 = box.box
        assert 0 <= x1 < x2 <= info["width"] + 1 and 0 <= y1 < y2 <= info["height"] + 1
    for s in result.segments:
        assert 0 <= s.start.seconds <= s.end.seconds <= info["duration_seconds"]
        assert s.images["crop"][:2] == b"\xff\xd8" and s.images["frame"][:2] == b"\xff\xd8"


def test_worker_analyses_evidence_without_changing_it(client: TestClient, weights: Path) -> None:  # noqa: ARG001
    case_id = _case(client)
    video = _upload(client, case_id, VIDEO, recording_started_at="2026-03-14T18:00:00Z")
    job = client.post(f"/api/video/videos/{video['id']}/analyse", json={"sample_fps": 5}).json()
    _run_worker_once()

    done = client.get(f"/api/video/jobs/{job['id']}").json()
    assert done["status"] == "completed", done["error"]
    assert done["hash_before_ok"] and done["hash_after_ok"] and not done["has_playable_copy"]  # MP4/H.264 plays as is
    assert done["stats"]["frames_analysed"] > 0 and done["stats"]["model"]["weights"] == "yolo26n.pt"
    assert done["video_info"]["width"] == 768 and done["counts"].get("person", 0) > 0

    people = client.get(f"/api/video/jobs/{job['id']}/appearances?category=person").json()
    first = people["items"][0]
    assert first["recorded_start"] is not None and first["has_crop"] and first["has_frame"]
    assert client.get(f"/api/video/appearances/{first['id']}/image?kind=frame").content[:2] == b"\xff\xd8"
    boxes = client.get(f"/api/video/jobs/{job['id']}/detections?start={first['start_seconds']}&end={first['end_seconds']}&appearance_id={first['id']}").json()
    assert len(boxes) == first["detection_count"] and all(b["track_id"] == first["track_id"] for b in boxes)
    assert client.get(f"/api/evidence/{video['id']}/file").content == VIDEO.read_bytes()
    custody = client.post(f"/api/evidence/{video['id']}/verify").json()
    assert custody["last_check"]["result"] == "verified"

    # A clip around the appearance: a new file of the requested length.
    clip = client.post(f"/api/video/appearances/{first['id']}/clip", json={"before": 1, "after": 1}).json()
    _run_worker_once()
    r = client.get(f"/api/video/jobs/{clip['id']}/clip")
    assert r.status_code == 200
    from app.video import media

    out = Path(os.environ["STORAGE_DIR"]) / "clip_check.mp4"
    out.write_bytes(r.content)
    expected = clip["params"]["end"] - clip["params"]["start"]
    assert abs(media.probe(out)["duration_seconds"] - expected) < 0.5


def test_avi_gets_a_playable_copy_with_the_same_timing(client: TestClient, weights: Path, tmp_path: Path) -> None:  # noqa: ARG001
    avi = tmp_path / "gate_camera.avi"
    subprocess.run(["ffmpeg", "-v", "error", "-i", str(VIDEO), "-t", "12", "-c:v", "mpeg4", "-q:v", "4", "-an", str(avi)], check=True)
    case_id = _case(client)
    video = _upload(client, case_id, avi)
    job = client.post(f"/api/video/videos/{video['id']}/analyse").json()
    _run_worker_once()
    done = client.get(f"/api/video/jobs/{job['id']}").json()
    assert done["status"] == "completed", done["error"]
    assert done["has_playable_copy"] and done["video_info"]["codec"] == "mpeg4"

    token = client.post(f"/api/evidence/{video['id']}/media-link").json()["token"]
    played = client.get(f"/api/evidence/{video['id']}/media?token={token}")
    copy = tmp_path / "copy.mp4"
    copy.write_bytes(played.content)
    probe = json.loads(subprocess.run(["ffprobe", "-v", "error", "-print_format", "json", "-show_streams", "-show_format", str(copy)],
                                      capture_output=True, text=True, check=True).stdout)
    v = next(s for s in probe["streams"] if s["codec_type"] == "video")
    assert v["codec_name"] == "h264" and abs(float(probe["format"]["duration"]) - done["video_info"]["duration_seconds"]) < 0.2
    assert client.get(f"/api/evidence/{video['id']}/file").content == avi.read_bytes()  # original kept as uploaded
