"""Find in CCTV (faces), stage 1: face-indexing jobs and face references from case people's photographs.

These tests run without OpenCV or the face models: results are written to the database the way the
worker writes them. tests/test_video_faces_models.py runs the real models (video-worker image only).
"""

import io

import pytest
from fastapi.testclient import TestClient
from PIL import Image
from sqlalchemy import func, select

from tests.test_video_intelligence import _case, _finish, _member, _session, _video


def _png(color: str = "teal") -> bytes:
    buf = io.BytesIO()
    Image.new("RGB", (60, 80), color).save(buf, format="PNG")
    return buf.getvalue()


def _person(client: TestClient, case_id: str, name: str = "Ritu Sharma") -> str:
    r = client.post(f"/api/cases/{case_id}/persons", json={"name": name, "role": "witness"})
    assert r.status_code == 201, r.text
    return r.json()["id"]


def _photo(client: TestClient, person_id: str, color: str = "teal"):  # noqa: ANN202
    return client.post(f"/api/persons/{person_id}/photo", data={"permission_confirmed": "true"}, files={"file": ("p.png", _png(color), "image/png")})


def _analysed(client: TestClient, case_id: str) -> str:
    video = _video(client, case_id).json()
    job = client.post(f"/api/video/videos/{video['id']}/analyse").json()
    _finish(job["id"], [(1, "person", 1.0, 9.0, 0.9), (2, "car", 2.0, 5.0, 0.8)])
    return job["id"]


def _refs(person_id: str):  # noqa: ANN202
    from app.models import PersonFaceReference

    with _session() as db:
        return db.scalars(select(PersonFaceReference).where(PersonFaceReference.person_id == person_id)).all()


# ---- face references follow the person's photograph ---------------------------------------------


def test_a_face_reference_is_requested_for_each_photo_and_removed_with_it(client: TestClient) -> None:
    from app.models import PersonFaceReference

    case_id = _case(client)
    pid = _person(client, case_id)
    assert _refs(pid) == []

    assert _photo(client, pid).status_code == 200
    [ref] = _refs(pid)
    assert ref.status == "pending" and ref.case_id == case_id and ref.vector is None

    with _session() as db:  # the worker made it ready
        row = db.get(PersonFaceReference, ref.id)
        row.status, row.vector, row.face_width_px = "ready", b"\x00" * 512, 40.0
        db.commit()
    assert _photo(client, pid, "navy").status_code == 200  # replaced: a new reference is needed
    [again] = _refs(pid)
    assert again.id == ref.id and again.status == "pending" and again.vector is None and again.face_width_px is None
    assert again.photo_sha256 != ref.photo_sha256

    assert client.delete(f"/api/persons/{pid}/photo").status_code == 200
    assert _refs(pid) == []

    assert _photo(client, pid).status_code == 200
    assert len(_refs(pid)) == 1
    assert client.delete(f"/api/persons/{pid}").status_code in (200, 204)
    assert _refs(pid) == []


def test_photos_added_before_face_search_get_references(client: TestClient) -> None:
    from app.models import PersonFaceReference
    from app.services import video_faces

    case_id = _case(client)
    with_photo, without = _person(client, case_id, "A"), _person(client, case_id, "B")
    assert _photo(client, with_photo).status_code == 200
    with _session() as db:  # as if the photo had been uploaded before this feature existed
        db.query(PersonFaceReference).delete()
        db.commit()
    with _session() as db:
        assert video_faces.ensure_references(db, case_id) == 1
    with _session() as db:
        assert video_faces.ensure_references(db, case_id) == 0  # already queued
    assert len(_refs(with_photo)) == 1 and _refs(without) == []


def test_the_worker_records_each_face_reference_in_the_audit_log(client: TestClient, monkeypatch: pytest.MonkeyPatch) -> None:
    from app.models import PersonFaceReference
    from app.video import worker

    case_id = _case(client)
    good, bad = _person(client, case_id, "Kavya Nair"), _person(client, case_id, "Vivek Rana")
    _photo(client, good)
    _photo(client, bad, "navy")

    def fake(db, ref) -> None:  # noqa: ANN001
        if ref.person_id == bad:
            raise worker.JobFailed("No face was found in the photograph. Use a clear photograph of the face.")
        ref.vector, ref.model, ref.face_width_px, ref.faces_in_photo = b"\x01" * 512, "sface_2021dec", 41.0, 1

    monkeypatch.setattr(worker, "process_face_reference", fake)
    assert worker.claim_face_reference("w1") and worker.claim_face_reference("w1")
    assert worker.claim_face_reference("w1") is False  # nothing left
    with _session() as db:
        rows = {r.person_id: r for r in db.scalars(select(PersonFaceReference))}
    assert rows[good].status == "ready" and rows[good].processed_at is not None
    assert rows[bad].status == "failed" and rows[bad].vector is None and "No face" in rows[bad].error
    audit = [e for e in client.get(f"/api/audit?case_id={case_id}&limit=50").json()["items"] if e["action"] == "person.face_reference_processed"]
    assert len(audit) == 2 and all(e["actor_name"] == "KATHAN system" for e in audit)
    assert all("vector" not in e["details"] for e in audit)  # face vectors never go into the audit log


# ---- face-indexing jobs ----------------------------------------------------------------------------


def test_only_analysts_index_faces_and_only_of_completed_analyses(client: TestClient) -> None:
    case_id = _case(client)
    analysis = _analysed(client, case_id)
    viewer = _member(client, case_id, "VIEW-1", "viewer")
    assert viewer.post(f"/api/video/jobs/{analysis}/faces").status_code == 403
    from tests.test_case_access import _investigator

    outsider = _investigator("OUT-1")
    assert outsider.post(f"/api/video/jobs/{analysis}/faces").status_code == 404

    r = client.post(f"/api/video/jobs/{analysis}/faces")
    assert r.status_code == 201, r.text
    job = r.json()
    assert job["kind"] == "faces" and job["status"] == "queued" and job["params"] == {"analysis_job_id": analysis}
    s = job["settings"]
    assert s["sample_fps"] == 2 and s["min_face_px"] == 24 and s["faces_per_track"] == 5 and s["threshold"] == 0.363
    assert client.post(f"/api/video/jobs/{analysis}/faces").status_code == 409  # already queued
    assert client.post(f"/api/video/jobs/{job['id']}/faces").status_code == 404  # a faces job is not an analysis

    queued = client.post(f"/api/video/videos/{_video(client, case_id, 'b.mp4', b'\x00\x00\x00\x18ftypisom' + b'\x01' * 4096).json()['id']}/analyse").json()
    assert client.post(f"/api/video/jobs/{queued['id']}/faces").status_code == 422
    actions = [e["action"] for e in client.get(f"/api/audit?case_id={case_id}&limit=50").json()["items"]]
    assert "video.faces_requested" in actions

    # The face job does not replace the analysis shown for the video.
    [video, _] = sorted(client.get(f"/api/video/cases/{case_id}/videos").json(), key=lambda v: v["analysis"] is None)
    assert video["analysis"]["id"] == analysis and video["analysis"]["kind"] == "analysis"


def test_a_completed_analysis_queues_face_indexing(client: TestClient, monkeypatch: pytest.MonkeyPatch) -> None:
    from app.core.config import get_settings
    from app.models import VideoJob
    from app.video import worker

    case_id = _case(client)
    video = _video(client, case_id).json()
    job = client.post(f"/api/video/videos/{video['id']}/analyse").json()
    monkeypatch.setattr(worker, "run_analysis", lambda job_id, beat: None)  # noqa: ARG005
    with _session() as db:
        worker.claim(db, "w1")
    worker.process(job["id"])
    with _session() as db:
        faces = db.scalars(select(VideoJob).where(VideoJob.kind == "faces")).all()
    assert len(faces) == 1 and faces[0].params == {"analysis_job_id": job["id"]} and faces[0].status == "queued"
    audit = client.get(f"/api/audit?case_id={case_id}&limit=50").json()["items"]
    assert any(e["action"] == "video.faces_requested" and e["details"].get("automatic") for e in audit)

    monkeypatch.setattr(get_settings(), "video_faces", False)  # turned off: no face indexing
    again = client.post(f"/api/video/videos/{video['id']}/analyse").json()
    with _session() as db:
        worker.claim(db, "w1")
    worker.process(again["id"])
    with _session() as db:
        assert db.scalar(select(func.count()).select_from(VideoJob).where(VideoJob.kind == "faces")) == 1


def test_a_failed_face_job_keeps_no_partial_results(client: TestClient, monkeypatch: pytest.MonkeyPatch) -> None:
    from app.models import VideoAppearance, VideoFace, VideoFaceTrack, VideoJob
    from app.video import worker

    case_id = _case(client)
    analysis = _analysed(client, case_id)
    job = client.post(f"/api/video/jobs/{analysis}/faces").json()

    def half_done(job_id: str, beat) -> None:  # noqa: ANN001, ARG001
        with _session() as db:
            a = db.scalar(select(VideoAppearance).where(VideoAppearance.job_id == analysis, VideoAppearance.category == "person"))
            db.add(VideoFaceTrack(job_id=job_id, appearance_id=a.id, frames_checked=4, faces_found=1, faces_too_small=0, faces_kept=1, largest_face_px=30))
            db.add(VideoFace(job_id=job_id, appearance_id=a.id, frame_number=50, seconds=2.0, box=[0, 0, 30, 30], width_px=30, detector_score=0.9,
                             frontal=0.8, sharpness=50, quality=0.6, model="sface_2021dec", vector=b"\x00" * 512))
            db.commit()
        raise worker.JobFailed("The face models could not be loaded, so faces were not indexed.")

    monkeypatch.setattr(worker, "run_faces", half_done)
    with _session() as db:
        assert worker.claim(db, "w1").id == job["id"]
    worker.process(job["id"])
    with _session() as db:
        assert db.get(VideoJob, job["id"]).status == "failed"
        assert db.scalar(select(func.count()).select_from(VideoFace)) == 0
        assert db.scalar(select(func.count()).select_from(VideoFaceTrack)) == 0
        assert db.scalar(select(func.count()).select_from(VideoAppearance).where(VideoAppearance.job_id == analysis)) == 2  # analysis untouched
    audit = client.get(f"/api/audit?case_id={case_id}&limit=50").json()["items"]
    failed = next(e for e in audit if e["action"] == "video.faces_failed")
    assert failed["summary"].startswith("Face indexing of") and "models could not be loaded" in failed["details"]["error"]


def test_face_indexing_plans_about_two_checks_per_second_per_track(client: TestClient) -> None:
    from app.models import VideoAppearance, VideoDetection, VideoJob
    from app.video import worker

    case_id = _case(client)
    analysis = _analysed(client, case_id)
    with _session() as db:  # replace the person's boxes with a 5 fps track of 10 seconds (frames at 25 fps)
        a = db.scalar(select(VideoAppearance).where(VideoAppearance.job_id == analysis, VideoAppearance.category == "person"))
        db.query(VideoDetection).filter(VideoDetection.appearance_id == a.id).delete()
        for i in range(50):
            db.add(VideoDetection(job_id=analysis, appearance_id=a.id, track_id=1, frame_number=i * 5, seconds=i * 0.2, label="person",
                                  confidence=0.9, x1=10, y1=20, x2=110, y2=220))
        db.commit()
        plan, numbers = worker._face_plan(db, analysis, 2.0)
        job = db.get(VideoJob, analysis)
        assert job.kind == "analysis"
    person_boxes = sum(len(v) for v in plan.values())
    assert person_boxes == 21  # boxes at 0.0-9.8 s: one per half-second slot, 0.0 to 10.0
    assert all(aid == a.id for v in plan.values() for aid, _, _ in v)  # vehicles are never looked at for faces
    assert list(numbers) == [a.id]


def test_a_failed_photo_save_leaves_no_file_behind(client: TestClient, monkeypatch: pytest.MonkeyPatch) -> None:
    from app.core.config import get_settings
    from app.services import video_faces

    case_id = _case(client)
    pid = _person(client, case_id)
    folder = get_settings().storage_dir / "cases" / case_id / "photos"

    def broken(db, person) -> None:  # noqa: ANN001
        raise RuntimeError("face reference table missing")

    monkeypatch.setattr(video_faces, "photo_changed", broken)
    with pytest.raises(RuntimeError):
        _photo(client, pid)
    assert not folder.exists() or list(folder.glob(f"{pid}_*")) == []  # the cleaned copy was removed again
    assert _refs(pid) == []
    person = next(p for p in client.get(f"/api/cases/{case_id}").json()["persons"] if p["id"] == pid)
    assert person["has_photo"] is False
