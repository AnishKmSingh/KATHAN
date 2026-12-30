"""Find in CCTV (faces) with the real models: YuNet + SFace, and the face-indexing job on real footage.

Runs only in the video-worker image (OpenCV with the face models); skipped elsewhere. Footage and
photographs are never part of the repository: point the tests at local test data. They are uploaded
into the separate test database and temporary storage that conftest.py sets up.

    docker compose run --rm --no-deps -v ~/KATHAN_MEVA_demo:/meva:ro \
        -e FACE_TEST_PHOTOS=/meva/case/people -e FACE_TEST_VIDEO=/meva/case/G508_2018-05-14_1605-1620.mp4 \
        -e POSTGRES_DB=kathan_faces video-worker python -m pytest -q -s tests/test_video_faces_models.py

Without FACE_TEST_VIDEO only the quick model tests run; without FACE_TEST_PHOTOS those are skipped too.
"""

import json
import os
import time
from pathlib import Path

import numpy as np
import pytest
from fastapi.testclient import TestClient

cv2 = pytest.importorskip("cv2")

PHOTOS = Path(os.environ.get("FACE_TEST_PHOTOS", "/nonexistent"))
VIDEO = Path(os.environ.get("FACE_TEST_VIDEO", "/nonexistent"))
REPORT = os.environ.get("FACE_TEST_REPORT")  # optional: write the measured numbers here as JSON


@pytest.fixture(scope="module")
def model():  # noqa: ANN201
    from app.video.faces import YuNetSFace
    from app.video.models import ensure_faces

    try:
        folder = ensure_faces()
    except Exception as exc:  # noqa: BLE001
        pytest.skip(f"Face models not available: {exc}")
    return YuNetSFace(folder.parent, min_face_px=24)


def _photos() -> list[Path]:
    found = sorted(p for p in PHOTOS.glob("*") if p.suffix.lower() in {".png", ".jpg", ".jpeg", ".webp"}) if PHOTOS.is_dir() else []
    if not found:
        pytest.skip("Set FACE_TEST_PHOTOS to a folder of face photographs")
    return found


def test_the_best_faces_of_a_track_are_kept(model) -> None:  # noqa: ANN001, ARG001
    from app.video.faces import Face, TrackFaces

    t = TrackFaces(keep=2)
    for i, q in enumerate([0.2, 0.9, 0.5, 0.7]):
        t.add(i, i / 2, Face((0, 0, 30, 30), 30, 0.9, 0.5, 10, q, np.ones(128, np.float32), np.zeros((4, 4, 3), np.uint8)), "ok")
    t.add(9, 4.5, Face((0, 0, 10, 10), 10, 0.9, 0.5, 10, 0.1), "too_small")
    t.add(10, 5.0, None, "none")
    assert [f.quality for _, _, f in t.best] == [0.9, 0.7]
    assert (t.frames_checked, t.faces_found, t.too_small, t.largest_px) == (6, 5, 1, 30)


def test_a_face_in_a_photo_matches_itself_and_tiny_faces_are_not_used(model) -> None:  # noqa: ANN001
    photo = _photos()[0]
    image = cv2.imread(str(photo))
    faces, reason = model.faces_in_photo(image)
    assert reason == "ok", f"{photo.name}: {reason}"
    face = faces[0]
    assert face.vector.shape == (128,) and abs(float(np.linalg.norm(face.vector)) - 1) < 1e-4
    assert face.crop is not None and face.width_px >= 24

    from app.video.faces import SFACE_THRESHOLD, cosine

    smaller = cv2.resize(image, None, fx=0.85, fy=0.85, interpolation=cv2.INTER_AREA)
    again, _ = model.faces_in_photo(smaller)
    if again[0].vector is not None:
        assert cosine(face.vector, again[0].vector) > SFACE_THRESHOLD  # the same photograph, a little smaller

    scale = 16 / face.width_px  # shrink until the face is about 16 px wide: below the 24 px minimum
    tiny = cv2.resize(image, None, fx=scale, fy=scale, interpolation=cv2.INTER_AREA)
    faces, reason = model.faces_in_photo(tiny)
    assert reason in ("too_small", "none") and all(f.vector is None for f in faces if f.width_px < 24)


def test_a_face_is_only_taken_from_inside_the_persons_own_box(model) -> None:  # noqa: ANN001
    photo = _photos()[0]
    image = cv2.imread(str(photo))
    faces, _ = model.faces_in_photo(image)
    x1, y1, x2, y2 = faces[0].box
    h, w = image.shape[:2]
    person = (max(0, x1 - (x2 - x1)), max(0, y1 - 0.3 * (y2 - y1)), min(w, x2 + (x2 - x1)), h)
    found, reason = model.faces_in_person(image, person)
    assert reason == "ok" and abs(found.box[0] - x1) < 4 and abs(found.box[1] - y1) < 4
    elsewhere = (0, 0, max(1, x1 - 5), h) if x1 > 30 else (min(w - 2, x2 + 5), 0, w, h)
    assert model.faces_in_person(image, elsewhere)[0] is None or model.faces_in_person(image, elsewhere)[0].box[0] >= elsewhere[0]


def test_the_worker_indexes_faces_of_tracked_people_on_real_footage(client: TestClient, model) -> None:  # noqa: ANN001, ARG001
    """Analysis, then face indexing (automatically queued), then the case people's photographs."""
    if not VIDEO.is_file():
        pytest.skip("Set FACE_TEST_VIDEO to a test video")
    from sqlalchemy import select

    from app.db.session import get_sessionmaker
    from app.models import PersonFaceReference, VideoAppearance, VideoFace, VideoFaceTrack
    from app.services import storage
    from app.video import worker

    def run_one() -> str:
        with get_sessionmaker()() as db:
            job = worker.claim(db, "test-worker")
        assert job is not None
        worker.process(job.id)
        return job.id

    case_id = client.post("/api/cases", json={"case_number": "FACES-1", "title": "Faces", "category": "Test", "incident_date": "2018-05-14"}).json()["id"]
    r = client.post(f"/api/cases/{case_id}/evidence", data={"category": "video", "recording_started_at": "2018-05-14T16:05:00Z"},
                    files={"file": (VIDEO.name, VIDEO.read_bytes(), "video/mp4")})
    assert r.status_code == 201, r.text
    video = r.json()
    analysis = client.post(f"/api/video/videos/{video['id']}/analyse").json()
    started = time.monotonic()
    assert run_one() == analysis["id"]
    analysis_wall = time.monotonic() - started
    done = client.get(f"/api/video/jobs/{analysis['id']}").json()
    assert done["status"] == "completed", done["error"]

    started = time.monotonic()
    faces_job_id = run_one()  # queued automatically when the analysis completed
    faces_wall = time.monotonic() - started
    faces = client.get(f"/api/video/jobs/{faces_job_id}").json()
    assert faces["kind"] == "faces" and faces["status"] == "completed", faces["error"]
    assert faces["hash_before_ok"] and faces["hash_after_ok"]
    stats = faces["stats"]

    with get_sessionmaker()() as db:
        people = db.scalars(select(VideoAppearance).where(VideoAppearance.job_id == analysis["id"], VideoAppearance.category == "person")).all()
        tracks = {t.appearance_id: t for t in db.scalars(select(VideoFaceTrack).where(VideoFaceTrack.job_id == faces_job_id))}
        rows = db.scalars(select(VideoFace).where(VideoFace.job_id == faces_job_id)).all()
    assert set(tracks) == {p.id for p in people}  # every tracked person is accounted for, with or without a face
    per_track: dict[str, int] = {}
    for f in rows:
        per_track[f.appearance_id] = per_track.get(f.appearance_id, 0) + 1
        assert f.width_px >= 24 and len(np.frombuffer(f.vector, np.float32)) == 128
        assert storage.absolute_path(f.crop_path).read_bytes()[:2] == b"\xff\xd8"
    assert all(n <= 5 for n in per_track.values())
    assert all(tracks[a].faces_kept == n for a, n in per_track.items())
    assert client.get(f"/api/evidence/{video['id']}/file").content == VIDEO.read_bytes()  # original unchanged

    refs = {}
    if PHOTOS.is_dir():
        for photo in sorted(p for p in PHOTOS.glob("*") if p.suffix.lower() in {".png", ".jpg", ".jpeg"}):
            pid = client.post(f"/api/cases/{case_id}/persons", json={"name": photo.stem, "role": "other"}).json()["id"]
            assert client.post(f"/api/persons/{pid}/photo", data={"permission_confirmed": "true"},
                               files={"file": (photo.name, photo.read_bytes(), "image/png")}).status_code == 200
            assert worker.claim_face_reference("test-worker")
            with get_sessionmaker()() as db:
                ref = db.scalar(select(PersonFaceReference).where(PersonFaceReference.person_id == pid))
                refs[photo.name] = {"status": ref.status, "face_width_px": ref.face_width_px, "faces_in_photo": ref.faces_in_photo, "error": ref.error}

    report = {
        "video": VIDEO.name,
        "analysis": {"wall_seconds": round(analysis_wall, 1), "processing_seconds": done["stats"].get("processing_seconds"),
                     "person_tracks": len(people)},
        "faces": {k: stats.get(k) for k in ("person_tracks", "tracks_with_usable_face", "tracks_without_usable_face", "faces_kept",
                                            "faces_found", "faces_too_small", "person_boxes_checked", "frames_checked",
                                            "processing_seconds", "cpu_seconds", "video_seconds", "seconds_per_video_minute", "cpus")},
        "faces_job_wall_seconds": round(faces_wall, 1),
        "face_width_px_of_kept_faces": {"min": min((f.width_px for f in rows), default=None), "median": float(np.median([f.width_px for f in rows])) if rows else None,
                                        "max": max((f.width_px for f in rows), default=None)},
        "references": refs,
    }
    print(json.dumps(report, indent=2))
    if REPORT:
        Path(REPORT).write_text(json.dumps(report, indent=2))
