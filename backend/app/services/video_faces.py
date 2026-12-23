"""Find in CCTV (faces): indexing jobs and face references for the people registered in a case.

The face models run in the video-worker (app/video/faces.py). This module only queues work and
keeps the database in step:

- A face-indexing job reads the faces of the people an analysis already tracked (it does not run
  detection again). One is queued automatically when an analysis completes.
- A face reference is made from a case person's profile photograph, and only from that. It is
  compared only with the videos of the same case.
"""

import hashlib

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.config import get_settings
from app.core.errors import ConflictError, NotFoundError, ValidationFailed
from app.models import EvidenceItem, Person, PersonFaceReference, User, VideoJob
from app.services import access, audit, storage

FACE_MODEL_LABEL = "YuNet 2023mar + SFace 2021dec (OpenCV Zoo)"


# ---- face indexing jobs -----------------------------------------------------------------------


def face_settings() -> dict:
    s = get_settings()
    return {"model": FACE_MODEL_LABEL, "sample_fps": s.video_face_fps, "min_face_px": s.video_face_min_px,
            "faces_per_track": s.video_faces_per_track, "threshold": s.video_face_threshold}


def latest_face_job(db: Session, analysis_id: str, statuses: tuple[str, ...] | None = None) -> VideoJob | None:
    query = select(VideoJob).where(VideoJob.kind == "faces", VideoJob.params["analysis_job_id"].as_string() == analysis_id)
    if statuses:
        query = query.where(VideoJob.status.in_(statuses))
    return db.scalar(query.order_by(VideoJob.created_at.desc()).limit(1))


def new_face_job(db: Session, analysis: VideoJob, requested_by_id: str | None) -> VideoJob:
    """Queue face indexing of a completed analysis. The caller audits and commits."""
    job = VideoJob(
        case_id=analysis.case_id, evidence_item_id=analysis.evidence_item_id, kind="faces", status="queued", stage="queued",
        requested_by_id=requested_by_id, source_sha256=analysis.source_sha256, settings=face_settings(),
        params={"analysis_job_id": analysis.id}, stats={},
    )
    db.add(job)
    db.flush()
    return job


def start_face_index(db: Session, user: User, analysis_id: str) -> VideoJob:
    """Index faces for an analysis made before face indexing existed (or index them again)."""
    analysis = db.get(VideoJob, analysis_id)
    if not analysis or analysis.kind != "analysis":
        raise NotFoundError("Video analysis not found.")
    access.require(db, user, analysis.case_id, "analyst", not_found="Video analysis not found.")
    if analysis.status != "completed":
        raise ValidationFailed("Faces can only be indexed once the video analysis has completed.")
    db.execute(select(VideoJob.id).where(VideoJob.id == analysis.id).with_for_update())
    if latest_face_job(db, analysis.id, ("queued", "running")):
        raise ConflictError("Faces in this video are already being indexed.")
    item = db.get(EvidenceItem, analysis.evidence_item_id)
    job = new_face_job(db, analysis, user.id)
    audit.record(
        db, action="video.faces_requested", summary=f"Requested face indexing of {item.label} '{item.title}'", user=user,
        case_id=analysis.case_id, entity_type="video_job", entity_id=job.id,
        details={"analysis_job_id": analysis.id, "evidence_code": item.evidence_code, **job.settings},
    )
    db.commit()
    return job


# ---- face references from case people's photographs ---------------------------------------------


def photo_changed(db: Session, person: Person) -> str | None:
    """A person's photograph was added or replaced: ask the worker for a new face reference.

    Returns the old reference's face image path, to delete after the commit. The caller commits."""
    ref = db.scalar(select(PersonFaceReference).where(PersonFaceReference.person_id == person.id))
    old_crop = None
    if ref is None:
        ref = PersonFaceReference(case_id=person.case_id, person_id=person.id)
        db.add(ref)
    else:
        old_crop = ref.crop_path
    ref.photo_sha256, ref.status, ref.error = person.photo_sha256, "pending", None
    ref.faces_in_photo = ref.face_box = ref.face_width_px = ref.quality = ref.model = ref.vector = ref.crop_path = ref.processed_at = None
    return old_crop


def photo_removed(db: Session, person: Person, *, delete: bool = True) -> str | None:
    """A person's photograph was removed: its face reference goes too. Returns the face image path to delete.

    delete=False when the person is being deleted (the database removes the reference with them)."""
    ref = db.scalar(select(PersonFaceReference).where(PersonFaceReference.person_id == person.id))
    if ref is None:
        return None
    crop = ref.crop_path
    if delete:
        db.delete(ref)
    return crop


def ensure_references(db: Session, case_id: str) -> int:
    """Queue face references for photographs added before face search existed. Returns how many were queued."""
    refs = {r.person_id: r for r in db.scalars(select(PersonFaceReference).where(PersonFaceReference.case_id == case_id))}
    queued, old_crops = 0, []
    for person in db.scalars(select(Person).where(Person.case_id == case_id, Person.photo_path.is_not(None))):
        ref = refs.get(person.id)
        if ref is None or ref.photo_sha256 != person.photo_sha256:
            old_crops.append(photo_changed(db, person))
            queued += 1
    if queued:
        db.commit()
        for crop in filter(None, old_crops):
            storage.delete_file(crop)
    return queued


# ---- Find in CCTV: search ------------------------------------------------------------------------

NOTICE = "Possible match only. Requires investigator confirmation."
SIGHTINGS_TITLE = "Investigator-confirmed CCTV sightings"
SIGHTINGS_FILE = "investigator_confirmed_cctv_sightings.csv"
SIGHTINGS_SOURCE = (
    "Generated by KATHAN from investigator decisions in Find in CCTV. Each row is a moment an investigator confirmed "
    "as showing this case person after comparing a possible face match with the original video. A new version is "
    "made whenever a confirmation is added, changed or withdrawn."
)
REVIEW_STATUSES = ("confirmed", "rejected", "needs_review")


def _clock(seconds: float) -> str:
    whole = int(seconds)
    m, s = divmod(whole, 60)
    h, m = divmod(m, 60)
    return f"{h}:{m:02d}:{s:02d}" if h else f"{m:02d}:{s:02d}"


def _person(db: Session, user: User, person_id: str, role: str) -> Person:
    person = db.get(Person, person_id)
    if not person:
        raise NotFoundError("Person not found.")
    access.require(db, user, person.case_id, role, not_found="Person not found.")
    return person


def _videos(db: Session, case_id: str) -> list[EvidenceItem]:
    return list(db.scalars(
        select(EvidenceItem).where(EvidenceItem.case_id == case_id, EvidenceItem.category == "video", EvidenceItem.is_current,
                                   EvidenceItem.approval_status == "approved").order_by(EvidenceItem.evidence_code)
    ))


def _latest(db: Session, item_id: str, kind: str, statuses: tuple[str, ...] | None = None) -> VideoJob | None:
    query = select(VideoJob).where(VideoJob.evidence_item_id == item_id, VideoJob.kind == kind)
    if statuses:
        query = query.where(VideoJob.status.in_(statuses))
    return db.scalar(query.order_by(VideoJob.created_at.desc()).limit(1))


def _at(item: EvidenceItem, seconds: float):  # noqa: ANN202
    from datetime import timedelta

    return item.recording_started_at + timedelta(seconds=seconds) if item.recording_started_at else None


def search_person(db: Session, user: User, person_id: str) -> dict:
    """Rank the tracked people in the case's videos by how similar their faces are to this person's photograph.

    Only this person's own photograph is used, and only this case's videos are searched.
    """
    import numpy as np

    from app.models import User as UserModel
    from app.models import VideoAppearance, VideoFace, VideoFaceReview, VideoFaceTrack

    person = _person(db, user, person_id, "viewer")
    ensure_references(db, person.case_id)
    threshold = get_settings().video_face_threshold
    ref = db.scalar(select(PersonFaceReference).where(PersonFaceReference.person_id == person.id))
    out: dict = {
        "person_id": person.id, "person_name": person.name, "notice": NOTICE, "threshold": threshold,
        "min_face_px": get_settings().video_face_min_px, "reference": None, "videos": [], "moments": [], "no_usable_face": [],
        "sightings_evidence": _sightings_out(db, person.case_id),
    }
    if ref is not None:
        out["reference"] = {"status": ref.status, "error": ref.error, "face_width_px": ref.face_width_px, "faces_in_photo": ref.faces_in_photo}
    vector = np.frombuffer(ref.vector, np.float32) if ref is not None and ref.status == "ready" and ref.vector else None
    reviews = {r.appearance_id: r for r in db.scalars(select(VideoFaceReview).where(VideoFaceReview.person_id == person.id))}
    names: dict[str, str | None] = {}

    def reviewer(uid: str | None) -> str | None:
        if uid and uid not in names:
            u = db.get(UserModel, uid)
            names[uid] = u.full_name if u else None
        return names.get(uid) if uid else None

    for item in _videos(db, person.case_id):
        # The newest COMPLETED analysis and its completed face index: a re-run that is queued, running,
        # failed or cancelled does not hide them.
        analysis = _latest(db, item.id, "analysis", ("completed",))
        newest = _latest(db, item.id, "analysis")
        rerun = newest is not None and newest.status in ("queued", "running") and (analysis is None or newest.created_at > analysis.created_at)
        faces_job = latest_face_job(db, analysis.id, ("completed",)) if analysis else None
        pending_faces = latest_face_job(db, analysis.id) if analysis and not faces_job else None
        video = {"evidence_id": item.id, "evidence_code": item.evidence_code, "title": item.title, "camera_id": item.camera_id,
                 "camera_location": item.camera_location, "has_recording_start": item.recording_started_at is not None,
                 "status": "ready", "message": None, "tracks": 0, "tracks_without_face": 0}
        if not analysis:
            video["status"] = "not_analysed"
            video["message"] = "The analysis is still running." if rerun else "Analyse this video in AI Video Intelligence first."
        elif not faces_job:
            if pending_faces is None:
                video["status"], video["message"] = "not_indexed", "Faces have not been indexed for this video's analysis."
            elif pending_faces.status in ("queued", "running"):
                video["status"], video["message"] = "indexing", "Faces are being indexed. Search again in a minute."
            else:
                video["status"], video["message"] = "failed", pending_faces.error or "Face indexing did not complete."
        elif rerun:
            video["message"] = "A newer analysis of this video is in progress. These results are from the last completed analysis."
        out["videos"].append(video)
        if video["status"] != "ready":
            continue
        appearances = {a.id: a for a in db.scalars(select(VideoAppearance).where(VideoAppearance.job_id == analysis.id, VideoAppearance.category == "person"))}
        tracks = list(db.scalars(select(VideoFaceTrack).where(VideoFaceTrack.job_id == faces_job.id)))
        video["tracks"] = len(tracks)
        best: dict[str, tuple[float, VideoFace]] = {}
        if vector is not None:
            for f in db.scalars(select(VideoFace).where(VideoFace.job_id == faces_job.id)):
                score = float(np.dot(vector, np.frombuffer(f.vector, np.float32)))
                if f.appearance_id not in best or score > best[f.appearance_id][0]:
                    best[f.appearance_id] = (score, f)
        for t in tracks:
            a = appearances.get(t.appearance_id)
            if a is None:
                continue
            base = {"appearance_id": a.id, "evidence_id": item.id, "evidence_code": item.evidence_code, "video_title": item.title,
                    "camera_id": item.camera_id, "camera_location": item.camera_location,
                    "start_seconds": a.start_seconds, "end_seconds": a.end_seconds,
                    "recorded_start": _at(item, a.start_seconds), "recorded_end": _at(item, a.end_seconds)}
            if t.faces_kept == 0:
                video["tracks_without_face"] += 1
                reason = (f"Faces seen were narrower than {out['min_face_px']} px" if t.faces_too_small
                          else "No face seen (turned away, hidden or too small to detect)")
                out["no_usable_face"].append({**base, "frames_checked": t.frames_checked, "faces_too_small": t.faces_too_small,
                                              "largest_face_px": t.largest_face_px, "reason": reason})
                continue
            if a.id not in best:
                continue
            score, face = best[a.id]
            r = reviews.get(a.id)
            out["moments"].append({
                **base, "face_id": face.id, "face_seconds": face.seconds, "face_width_px": face.width_px,
                "score": round(score, 4), "strength": "possible" if score >= threshold else "weak", "faces_used": t.faces_kept,
                "review": {"status": r.status, "note": r.note, "reviewed_by_name": reviewer(r.reviewed_by_id), "reviewed_at": r.reviewed_at} if r else None,
            })
    out["moments"].sort(key=lambda m: -m["score"])
    out["no_usable_face"].sort(key=lambda m: (m["evidence_code"], m["start_seconds"]))
    audit.record(
        db, action="video.face_search", summary=f"Searched the case's CCTV for possible face matches of {person.name}", user=user,
        case_id=person.case_id, entity_type="person", entity_id=person.id,
        details={"moments": len(out["moments"]), "possible": sum(1 for m in out["moments"] if m["strength"] == "possible"),
                 "no_usable_face": len(out["no_usable_face"]), "threshold": threshold,
                 "reference": out["reference"]["status"] if out["reference"] else "no photograph"},
    )
    db.commit()
    return out


def face_image(db: Session, user: User, face_id: str):  # noqa: ANN201
    from app.models import VideoAppearance, VideoFace

    face = db.get(VideoFace, int(face_id)) if face_id.isdigit() and len(face_id) < 19 else None
    appearance = db.get(VideoAppearance, face.appearance_id) if face else None
    if not face or not appearance or not face.crop_path:
        raise NotFoundError("Face image not found.")
    access.require(db, user, appearance.case_id, "viewer", not_found="Face image not found.")
    return storage.absolute_path(face.crop_path)


# ---- Find in CCTV: reviews and the confirmed-sightings evidence ---------------------------------


def review_moment(db: Session, user: User, person_id: str, appearance_id: str, status: str, note: str, score: float | None) -> dict:
    from app.models import VideoAppearance, VideoFaceReview

    if status not in (*REVIEW_STATUSES, "unreviewed"):
        raise ValidationFailed("Choose Confirm, Reject or Requires review.")
    person = _person(db, user, person_id, "analyst")
    a = db.get(VideoAppearance, appearance_id)
    if not a or a.case_id != person.case_id or a.category != "person":
        raise NotFoundError("Moment not found.")
    item = db.get(EvidenceItem, a.evidence_item_id)
    if status == "confirmed" and not item.recording_started_at:
        raise ValidationFailed(f"Set the recording start time of {item.evidence_code} first (Evidence Vault → Edit), so the sighting gets a clock time.")
    from app.db.base import utcnow

    r = db.scalar(select(VideoFaceReview).where(VideoFaceReview.person_id == person.id, VideoFaceReview.appearance_id == a.id))
    previous = r.status if r else "unreviewed"
    note = (note or "").strip()[:2000]
    if status == "unreviewed":
        if r:
            db.delete(r)
    else:
        if r is None:
            r = VideoFaceReview(case_id=person.case_id, person_id=person.id, appearance_id=a.id)
            db.add(r)
        r.status, r.note, r.score, r.reviewed_by_id, r.reviewed_at = status, note or None, score, user.id, utcnow()
    label = {"confirmed": "confirmed as", "rejected": "rejected as", "needs_review": "marked as needing review for", "unreviewed": "returned to unreviewed for"}[status]
    audit.record(
        db, action="video.face_reviewed",
        summary=f"Moment {_clock(a.start_seconds)}–{_clock(a.end_seconds)} in {item.label} {label} {person.name}",
        user=user, case_id=person.case_id, entity_type="person", entity_id=person.id,
        details={"appearance_id": a.id, "evidence_code": item.evidence_code, "start_seconds": a.start_seconds, "end_seconds": a.end_seconds,
                 "from": previous, "to": status, "note": note, "score": score},
    )
    db.flush()
    sightings = None
    if "confirmed" in (previous, status):  # the confirmed set (or a confirmed note) changed: new version of the sightings file
        sightings = write_sightings(db, person.case_id, user, f"{person.name}: moment {_clock(a.start_seconds)} in {item.evidence_code} {status.replace('_', ' ')}")
    db.commit()
    return {"status": status, "sightings_evidence": sightings or _sightings_out(db, person.case_id)}


def _sightings_item(db: Session, case_id: str) -> EvidenceItem | None:
    return db.scalar(select(EvidenceItem).where(EvidenceItem.case_id == case_id, EvidenceItem.is_current, EvidenceItem.category == "cctv",
                                                EvidenceItem.original_filename == SIGHTINGS_FILE, EvidenceItem.source_description == SIGHTINGS_SOURCE))


def _sightings_out(db: Session, case_id: str) -> dict | None:
    item = _sightings_item(db, case_id)
    return {"evidence_id": item.id, "evidence_code": item.evidence_code, "version": item.version, "records": item.record_count,
            "sha256": item.sha256} if item else None


def _sightings_csv(db: Session, case_id: str, tz: str) -> tuple[bytes, int]:
    import csv
    import io
    from zoneinfo import ZoneInfo

    from app.models import User as UserModel
    from app.models import VideoAppearance, VideoFaceReview

    zone = ZoneInfo(tz)
    rows = []
    for r in db.scalars(select(VideoFaceReview).where(VideoFaceReview.case_id == case_id, VideoFaceReview.status == "confirmed")):
        a = db.get(VideoAppearance, r.appearance_id)
        item = db.get(EvidenceItem, a.evidence_item_id) if a else None
        person = db.get(Person, r.person_id)
        if not a or not item or not person or not item.recording_started_at:
            continue
        who = db.get(UserModel, r.reviewed_by_id) if r.reviewed_by_id else None
        start, end = _at(item, a.start_seconds), _at(item, a.end_seconds)
        rows.append({
            "timestamp": start.astimezone(zone).isoformat(timespec="seconds"),
            "end_timestamp": end.astimezone(zone).isoformat(timespec="seconds"),
            "camera_id": item.camera_id or "", "camera_location": item.camera_location or "",
            "event": "investigator_confirmed_sighting",
            "description": (f"Investigator-confirmed CCTV sighting of {person.name}: a possible face match confirmed by "
                            f"{who.full_name if who else 'an investigator'} after checking the video (video time {_clock(a.start_seconds)}–{_clock(a.end_seconds)})."),
            "person": person.name, "person_id": person.id,
            "video_filename": item.original_filename, "video_evidence": item.evidence_code,
            "offset_seconds": round(a.start_seconds, 2), "end_offset_seconds": round(a.end_seconds, 2),
            "face_similarity": "" if r.score is None else round(r.score, 4),
            "confirmed_by": who.full_name if who else "", "confirmed_at": r.reviewed_at.astimezone(zone).isoformat(timespec="seconds"),
            "note": r.note or "", "appearance_id": a.id,
        })
    rows.sort(key=lambda x: (x["timestamp"], x["person"]))
    buf = io.StringIO()
    fields = ["timestamp", "end_timestamp", "camera_id", "camera_location", "event", "description", "person", "person_id", "video_filename",
              "video_evidence", "offset_seconds", "end_offset_seconds", "face_similarity", "confirmed_by", "confirmed_at", "note", "appearance_id"]
    writer = csv.DictWriter(buf, fieldnames=fields)
    writer.writeheader()
    writer.writerows(rows)
    return buf.getvalue().encode("utf-8"), len(rows)


def write_sightings(db: Session, case_id: str, user: User, reason: str) -> dict | None:
    """Write the case's confirmed sightings as a CSV evidence item: a new version each time they change.

    Every version keeps its own file and SHA-256 (the Evidence Vault's normal versioning). Each row is
    linked to the confirmed person, for the correlation engine. Not committed here.
    """
    import io

    from app.models import Case, EvidenceRecord
    from app.services import evidence as evidence_svc

    case = db.get(Case, case_id)
    data, count = _sightings_csv(db, case_id, case.timezone)
    current = _sightings_item(db, case_id)
    if current is None and count == 0:
        return None
    if current is not None and current.sha256 == hashlib.sha256(data).hexdigest():
        return _sightings_out(db, case_id)
    if current is None:
        item = evidence_svc._create_item(  # noqa: SLF001 - generated from investigator decisions, so not waiting for approval
            db, case, user, code=evidence_svc._next_code(db, case_id), version=1, file=io.BytesIO(data), filename=SIGHTINGS_FILE,  # noqa: SLF001
            mime_type="text/csv", category="cctv", title=SIGHTINGS_TITLE, source_description=SIGHTINGS_SOURCE,
        )
        audit.record(db, action="evidence.uploaded", summary=f"Generated evidence {item.evidence_code} '{SIGHTINGS_TITLE}' — {item.record_count} confirmed sighting(s) ({reason})",
                     user=user, case_id=case_id, entity_type="evidence", entity_id=item.id,
                     details={"category": "cctv", "original_filename": SIGHTINGS_FILE, "sha256": item.sha256, "records": item.record_count,
                              "version": 1, "generated": True, "reason": reason})
    else:
        item = evidence_svc._create_item(  # noqa: SLF001
            db, case, user, code=current.evidence_code, version=current.version + 1, file=io.BytesIO(data), filename=SIGHTINGS_FILE,
            mime_type="text/csv", category="cctv", title=SIGHTINGS_TITLE, source_description=SIGHTINGS_SOURCE,
        )
        current.is_current = False
        audit.record(db, action="evidence.superseded",
                     summary=f"Evidence {current.evidence_code} version {current.version} superseded by version {item.version}: {reason}",
                     user=user, case_id=case_id, entity_type="evidence", entity_id=current.id,
                     details={"evidence_code": current.evidence_code, "reason": reason, "result": "superseded", "version": current.version,
                              "sha256": current.sha256, "replaced_by": item.id, "new_version": item.version, "generated": True})
        audit.record(db, action="evidence.uploaded",
                     summary=f"Generated evidence {item.evidence_code} version {item.version} '{SIGHTINGS_TITLE}' — {item.record_count} confirmed sighting(s) ({reason})",
                     user=user, case_id=case_id, entity_type="evidence", entity_id=item.id,
                     details={"category": "cctv", "original_filename": SIGHTINGS_FILE, "sha256": item.sha256, "records": item.record_count,
                              "version": item.version, "replaces": current.id, "generated": True, "reason": reason})
    db.flush()
    for rec in db.scalars(select(EvidenceRecord).where(EvidenceRecord.evidence_item_id == item.id)):
        pid = (rec.raw or {}).get("person_id")
        if pid and db.get(Person, pid) is not None:
            rec.person_id = pid
    db.flush()
    return {"evidence_id": item.id, "evidence_code": item.evidence_code, "version": item.version, "records": item.record_count, "sha256": item.sha256}
