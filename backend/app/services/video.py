"""AI Video Intelligence for the API: start analyses, report progress, search what was found, review it.

The heavy work happens in the video-worker (app/video/worker.py). Every function here checks the
investigator's role in the video's case on the server; someone outside the case gets "not found".
"""

from datetime import datetime, timedelta
from pathlib import Path
from typing import Any

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.core.config import get_settings
from app.core.errors import ConflictError, NotFoundError, ValidationFailed
from app.db.base import utcnow
from app.models import EvidenceItem, User, VideoAppearance, VideoDetection, VideoJob, VideoPlateRead, VideoWorkerStatus
from app.schemas.video import (
    AppearanceTrackOut,
    TrackBox,
    PlateReadOut,
    AppearanceOut,
    AppearancePage,
    ClipRequest,
    DetectionOut,
    JobOut,
    ReviewRequest,
    StartAnalysis,
    VideoOut,
    WorkerStatus,
)
from app.services import access, audit, storage
from app.services import evidence as evidence_svc
from app.video import plates
from app.video.labels import CATEGORIES, LABELS

JOB_NOT_FOUND = "Video analysis not found."
APPEARANCE_NOT_FOUND = "Appearance not found."
ACTIVE = ("queued", "running")
WORKER_ONLINE = timedelta(seconds=45)
REVIEW_LABELS = {
    "confirmed": "confirmed by an investigator",
    "rejected": "rejected by an investigator",
    "needs_review": "marked as needing review",
    "unreviewed": "returned to unreviewed",
}


def _clock(seconds: float) -> str:
    whole = int(seconds)
    h, rest = divmod(whole, 3600)
    m, s = divmod(rest, 60)
    tenth = int(round((seconds - whole) * 10)) % 10
    return f"{h}:{m:02d}:{s:02d}.{tenth}" if h else f"{m:02d}:{s:02d}.{tenth}"


def _name(db: Session, user_id: str | None) -> str | None:
    user = db.get(User, user_id) if user_id else None
    return user.full_name if user else None


# ---- worker and jobs ------------------------------------------------------------------


def worker_status(db: Session) -> WorkerStatus:
    row = db.scalar(select(VideoWorkerStatus).order_by(VideoWorkerStatus.last_seen.desc()).limit(1))
    queued = db.scalar(select(func.count()).select_from(VideoJob).where(VideoJob.status == "queued")) or 0
    if not row:
        return WorkerStatus(online=False, queued_jobs=queued)
    return WorkerStatus(
        online=row.last_seen > utcnow() - WORKER_ONLINE, name=row.name, last_seen=row.last_seen, details=row.details, queued_jobs=queued
    )


def _progress(job: VideoJob) -> tuple[float | None, float | None]:
    """Percentage of frames read, and the remaining detection time, both from measured values only."""
    if job.status != "running" or job.stage not in ("detecting", "finding_faces") or not job.frames_total:
        return None, None
    percent = round(min(100.0, 100 * job.frames_read / job.frames_total), 1)
    started = job.stats.get("detect_started_at") if job.stats else None
    remaining = None
    if started and job.progress_at and job.frames_read:
        elapsed = (job.progress_at - datetime.fromisoformat(started)).total_seconds()
        # Only once the speed is known: at least 15 seconds and 3% of the video.
        if elapsed >= 15 and job.frames_read >= 0.03 * job.frames_total:
            remaining = round((job.frames_total - job.frames_read) * elapsed / job.frames_read)
    return percent, remaining


def job_out(db: Session, job: VideoJob) -> JobOut:
    out = JobOut.model_validate(job)
    out.has_playable_copy = bool(job.playback_path)
    out.has_output = bool(job.output_path) and job.status == "completed"
    out.requested_by_name = _name(db, job.requested_by_id)
    out.percent, out.seconds_remaining = _progress(job)
    if job.status == "completed" and job.kind == "analysis":
        out.counts = dict(db.execute(
            select(VideoAppearance.label, func.count()).where(VideoAppearance.job_id == job.id).group_by(VideoAppearance.label)
        ).all())
    return out


def get_job(db: Session, user: User, job_id: str, role: str = "viewer") -> VideoJob:
    job = db.get(VideoJob, job_id)
    if not job:
        raise NotFoundError(JOB_NOT_FOUND)
    access.require(db, user, job.case_id, role, not_found=JOB_NOT_FOUND)
    return job


def latest_analysis(db: Session, item_id: str, statuses: tuple[str, ...] = ("completed",)) -> VideoJob | None:
    return db.scalar(
        select(VideoJob)
        .where(VideoJob.evidence_item_id == item_id, VideoJob.kind == "analysis", VideoJob.status.in_(statuses))
        .order_by(VideoJob.created_at.desc())
        .limit(1)
    )


def list_videos(db: Session, user: User, case_id: str) -> list[VideoOut]:
    access.require(db, user, case_id)
    items = db.scalars(
        select(EvidenceItem)
        .where(EvidenceItem.case_id == case_id, EvidenceItem.category == "video", EvidenceItem.is_current, EvidenceItem.approval_status == "approved")
        .order_by(EvidenceItem.created_at.desc())
    )
    out = []
    for item in items:
        done = latest_analysis(db, item.id)
        newest = latest_analysis(db, item.id, ("queued", "running", "failed", "cancelled"))
        show_newest = newest and (not done or newest.created_at > done.created_at)
        out.append(VideoOut(
            id=item.id, evidence_code=item.evidence_code, label=item.label, title=item.title, original_filename=item.original_filename,
            file_type=item.file_type, file_size=item.file_size, sha256=item.sha256, camera_id=item.camera_id,
            camera_location=item.camera_location, recording_started_at=item.recording_started_at, created_at=item.created_at,
            approval_status=item.approval_status,
            analysis=job_out(db, done) if done else None,
            active_job=job_out(db, newest) if show_newest else None,
        ))
    return out


def start_analysis(db: Session, user: User, item_id: str, data: StartAnalysis) -> VideoJob:
    item = evidence_svc.get_item(db, item_id, user, "analyst")
    if item.category != "video":
        raise ValidationFailed("Only video evidence (CCTV / video) can be analysed here.")
    if item.approval_status != "approved" or not item.is_current:
        raise ValidationFailed("Only the current, approved version of a video can be analysed.")
    # One active analysis per video: lock the item so two clicks cannot queue two jobs.
    db.execute(select(EvidenceItem.id).where(EvidenceItem.id == item.id).with_for_update())
    if latest_analysis(db, item.id, ACTIVE):
        raise ConflictError("This video is already being analysed.")
    settings = get_settings()
    job = VideoJob(
        case_id=item.case_id, evidence_item_id=item.id, kind="analysis", status="queued", stage="queued",
        requested_by_id=user.id, source_sha256=item.sha256, params={}, stats={},
        settings={
            "model": data.model or settings.video_model,
            "sample_fps": data.sample_fps or settings.video_sample_fps,
            "image_size": data.image_size or settings.video_image_size,
            "confidence": settings.video_confidence,
            "track_seconds": settings.video_track_seconds,
            "gap_seconds": settings.video_gap_seconds,
            "device": settings.video_device,
            "categories": list(CATEGORIES),
            # Stage 2: number plates and appearance fingerprints of vehicles, for target search.
            "recognition": {"plates": True, "samples_per_track": settings.video_samples_per_track, "categories": ["vehicle"],
                            "plate_extra_frames": settings.video_plate_extra_frames, "plate_ocr_frames": settings.video_plate_ocr_frames,
                            "sample_max_side": settings.video_sample_max_side}
            if settings.video_recognition else None,
        },
    )
    db.add(job)
    db.flush()
    audit.record(
        db, action="video.analysis_requested", summary=f"Requested AI video analysis of {item.label} '{item.title}'",
        user=user, case_id=item.case_id, entity_type="video_job", entity_id=job.id,
        details={"evidence_code": item.evidence_code, "evidence_id": item.id, "sha256": item.sha256, **job.settings},
    )
    db.commit()
    return job


def cancel(db: Session, user: User, job_id: str) -> VideoJob:
    job = get_job(db, user, job_id, "analyst")
    if job.status not in ACTIVE:
        raise ConflictError("Only a queued or running job can be cancelled.")
    if job.status == "queued":
        job.status, job.stage, job.finished_at = "cancelled", "cancelled", utcnow()
    job.cancel_requested = True
    audit.record(db, action="video.cancel_requested", summary=f"Cancelled a video {job.kind}", user=user, case_id=job.case_id,
                 entity_type="video_job", entity_id=job.id, details={"status": job.status})
    db.commit()
    return job


# ---- what was found -------------------------------------------------------------------


def _appearance_out(db: Session, a: VideoAppearance, item: EvidenceItem) -> AppearanceOut:
    out = AppearanceOut.model_validate(a)
    out.has_crop, out.has_frame, out.has_plate_crop = bool(a.crop_path), bool(a.frame_path), bool(a.plate_crop_path)
    if a.plate_evidence:
        out.plate_evidence_label = plates.EVIDENCE_LABELS.get(a.plate_evidence)
    out.reviewed_by_name = _name(db, a.reviewed_by_id)
    if item.recording_started_at:
        out.recorded_start = item.recording_started_at + timedelta(seconds=a.start_seconds)
        out.recorded_end = item.recording_started_at + timedelta(seconds=a.end_seconds)
    span = f"from {_clock(a.start_seconds)} to {_clock(a.end_seconds)}" if a.end_seconds > a.start_seconds else f"at {_clock(a.start_seconds)}"
    out.explanation = (
        f"Detected as {a.label} in {a.detection_count} analysed frame{'s' if a.detection_count != 1 else ''} {span} of the video "
        f"(highest detector confidence {a.max_confidence:.0%}). Tracking ID {a.track_id} only links these frames within this "
        "analysis; it does not say who or what this is."
    )
    return out


def search(
    db: Session, user: User, job_id: str, *, category: str | None, label: str | None, start: float | None, end: float | None,
    min_confidence: float, review_status: str | None, sort: str, limit: int, offset: int,
) -> AppearancePage:
    job = get_job(db, user, job_id)
    if job.kind != "analysis":
        raise NotFoundError(JOB_NOT_FOUND)
    if category and category not in CATEGORIES:
        raise ValidationFailed(f"Unknown category '{category}'.")
    if label and label not in LABELS:
        raise ValidationFailed(f"Unknown object type '{label}'.")
    item = db.get(EvidenceItem, job.evidence_item_id)
    query = select(VideoAppearance).where(VideoAppearance.job_id == job.id, VideoAppearance.max_confidence >= min_confidence)
    if category:
        query = query.where(VideoAppearance.category == category)
    if label:
        query = query.where(VideoAppearance.label == label)
    if start is not None:
        query = query.where(VideoAppearance.end_seconds >= start)
    if end is not None:
        query = query.where(VideoAppearance.start_seconds <= end)
    if review_status:
        query = query.where(VideoAppearance.review_status == review_status)
    total = db.scalar(select(func.count()).select_from(query.subquery())) or 0
    order = {
        "time": (VideoAppearance.start_seconds, VideoAppearance.number),
        "confidence": (VideoAppearance.max_confidence.desc(), VideoAppearance.number),
        "duration": ((VideoAppearance.end_seconds - VideoAppearance.start_seconds).desc(), VideoAppearance.number),
    }.get(sort, (VideoAppearance.start_seconds,))
    rows = db.scalars(query.order_by(*order).limit(limit).offset(offset))
    counts = dict(db.execute(
        select(VideoAppearance.label, func.count()).where(VideoAppearance.job_id == job.id).group_by(VideoAppearance.label)
    ).all())
    return AppearancePage(total=total, counts=counts, items=[_appearance_out(db, a, item) for a in rows])


def get_appearance(db: Session, user: User, appearance_id: str, role: str = "viewer") -> VideoAppearance:
    a = db.get(VideoAppearance, appearance_id)
    if not a:
        raise NotFoundError(APPEARANCE_NOT_FOUND)
    access.require(db, user, a.case_id, role, not_found=APPEARANCE_NOT_FOUND)
    return a


def appearance_out(db: Session, a: VideoAppearance) -> AppearanceOut:
    return _appearance_out(db, a, db.get(EvidenceItem, a.evidence_item_id))


def detections(db: Session, user: User, job_id: str, start: float, end: float, appearance_id: str | None) -> list[DetectionOut]:
    """Boxes in a time window, so the player can draw them over the video."""
    job = get_job(db, user, job_id)
    if end < start or end - start > 120:
        raise ValidationFailed("Ask for at most 120 seconds of detections at a time.")
    query = select(VideoDetection).where(VideoDetection.job_id == job.id, VideoDetection.seconds >= start, VideoDetection.seconds <= end)
    if appearance_id:
        query = query.where(VideoDetection.appearance_id == appearance_id)
    rows = db.scalars(query.order_by(VideoDetection.seconds).limit(20000))
    return [
        DetectionOut(appearance_id=d.appearance_id, track_id=d.track_id, frame_number=d.frame_number, seconds=d.seconds,
                     label=d.label, confidence=d.confidence, box=[d.x1, d.y1, d.x2, d.y2])
        for d in rows
    ]


TRACK_BOX_LIMIT = 20000


def appearance_track(db: Session, user: User, appearance_id: str, face_id: int | None = None) -> AppearanceTrackOut:
    """Every analysed box of one appearance, read-only. A face is included only if it belongs to this appearance."""
    from app.models import VideoFace

    a = get_appearance(db, user, appearance_id)
    job = db.get(VideoJob, a.job_id)
    info, stats = (job.video_info or {}) if job else {}, (job.stats or {}) if job else {}
    fps = float(stats.get("source_fps") or info.get("fps") or 25)
    step = int(stats.get("sample_every_n_frames") or 1)
    rows = db.scalars(select(VideoDetection).where(VideoDetection.appearance_id == a.id).order_by(VideoDetection.seconds).limit(TRACK_BOX_LIMIT))
    face = None
    if face_id is not None:
        f = db.get(VideoFace, face_id)
        if f and f.appearance_id == a.id:
            face = TrackBox(seconds=f.seconds, box=list(f.box))
    return AppearanceTrackOut(
        appearance_id=a.id, number=a.number, label=a.label, start_seconds=a.start_seconds, end_seconds=a.end_seconds,
        width=info.get("width"), height=info.get("height"), tolerance=round(step / fps * 0.6 + 0.01, 4),
        boxes=[TrackBox(seconds=d.seconds, box=[d.x1, d.y1, d.x2, d.y2]) for d in rows], face=face,
    )


def plate_reads(db: Session, user: User, appearance_id: str) -> list[PlateReadOut]:
    """Every frame's OCR observation of this vehicle's plate, in video order."""
    a = get_appearance(db, user, appearance_id)
    rows = db.scalars(select(VideoPlateRead).where(VideoPlateRead.appearance_id == a.id).order_by(VideoPlateRead.seconds, VideoPlateRead.id))
    out = []
    for r in rows:
        o = PlateReadOut.model_validate(r)
        o.has_crop = bool(r.crop_path)
        out.append(o)
    return out


def plate_read_image(db: Session, user: User, read_id: str) -> Path:
    """One frame's plate image. Missing, image-less and not-yours all get the same answer."""
    missing = "Plate image not found."
    r = db.get(VideoPlateRead, int(read_id)) if read_id.isdigit() and len(read_id) < 19 else None
    a = db.get(VideoAppearance, r.appearance_id) if r else None
    if not r or not a or not r.crop_path:
        raise NotFoundError(missing)
    access.require(db, user, a.case_id, "viewer", not_found=missing)
    return storage.absolute_path(r.crop_path)


def image_path(db: Session, user: User, appearance_id: str, kind: str) -> Path:
    a = get_appearance(db, user, appearance_id)
    rel = {"crop": a.crop_path, "frame": a.frame_path, "plate": a.plate_crop_path}.get(kind)
    if not rel:
        raise NotFoundError("No image was saved for this appearance.")
    return storage.absolute_path(rel)


def review(db: Session, user: User, appearance_id: str, data: ReviewRequest) -> VideoAppearance:
    a = get_appearance(db, user, appearance_id, "analyst")
    item = db.get(EvidenceItem, a.evidence_item_id)
    previous = a.review_status
    a.review_status, a.review_note = data.status, data.note.strip() or None
    a.reviewed_by_id, a.reviewed_at = (None, None) if data.status == "unreviewed" else (user.id, utcnow())
    audit.record(
        db, action="video.appearance_reviewed",
        summary=f"Appearance {a.number} ({a.label}, {_clock(a.start_seconds)}) in {item.label} {REVIEW_LABELS[data.status]}",
        user=user, case_id=a.case_id, entity_type="video_appearance", entity_id=a.id,
        details={"job_id": a.job_id, "evidence_code": item.evidence_code, "number": a.number, "track_id": a.track_id, "label": a.label,
                 "start_seconds": a.start_seconds, "end_seconds": a.end_seconds, "from": previous, "to": data.status, "note": data.note.strip()},
    )
    db.commit()
    return a


def review_history(db: Session, user: User, appearance_id: str) -> list[dict[str, Any]]:
    from app.models import AuditLog

    a = get_appearance(db, user, appearance_id)
    rows = db.scalars(
        select(AuditLog).where(AuditLog.entity_type == "video_appearance", AuditLog.entity_id == a.id).order_by(AuditLog.created_at.desc())
    )
    return [{"at": r.created_at, "by": r.actor_name, "from": r.details.get("from"), "to": r.details.get("to"), "note": r.details.get("note")} for r in rows]


# ---- clips and playback ---------------------------------------------------------------


def request_clip(db: Session, user: User, appearance_id: str, data: ClipRequest) -> VideoJob:
    a = get_appearance(db, user, appearance_id, "analyst")
    item = db.get(EvidenceItem, a.evidence_item_id)
    analysis = db.get(VideoJob, a.job_id)
    duration = (analysis.video_info or {}).get("duration_seconds") or a.end_seconds
    start = max(0.0, round(a.start_seconds - data.before, 3))
    end = min(float(duration), round(a.end_seconds + data.after, 3))
    if end <= start:
        raise ValidationFailed("The clip would be empty.")
    job = VideoJob(
        case_id=a.case_id, evidence_item_id=item.id, kind="clip", status="queued", stage="queued", requested_by_id=user.id,
        source_sha256=item.sha256, settings={}, stats={}, params={"start": start, "end": end, "appearance_id": a.id, "number": a.number},
    )
    db.add(job)
    db.flush()
    audit.record(
        db, action="video.clip_requested", summary=f"Requested a clip of {item.label} from {_clock(start)} to {_clock(end)} (appearance {a.number})",
        user=user, case_id=a.case_id, entity_type="video_job", entity_id=job.id,
        details={"evidence_code": item.evidence_code, "start": start, "end": end, "appearance_id": a.id},
    )
    db.commit()
    return job


def clip_file(db: Session, user: User, job_id: str) -> tuple[Path, str]:
    job = get_job(db, user, job_id)
    if job.kind != "clip" or job.status != "completed" or not job.output_path:
        raise NotFoundError("This clip is not ready.")
    item = db.get(EvidenceItem, job.evidence_item_id)
    audit.record(
        db, action="video.clip_downloaded", summary=f"Downloaded a clip of {item.label} ({_clock(job.params['start'])}–{_clock(job.params['end'])})",
        user=user, case_id=job.case_id, entity_type="video_job", entity_id=job.id, details={"clip_sha256": job.output_sha256},
    )
    db.commit()
    stem = Path(item.original_filename).stem
    return storage.absolute_path(job.output_path), f"{item.evidence_code}_{stem}_{job.params['start']:.0f}s-{job.params['end']:.0f}s_clip.mp4"


def playback_source(db: Session, item: EvidenceItem) -> Path:
    """What the browser plays: the original when browsers can play it, else the copy made by the analysis."""
    job = latest_analysis(db, item.id)
    if job and job.playback_path:
        return storage.absolute_path(job.playback_path)
    if item.file_type in ("mp4", "mov"):
        return storage.absolute_path(item.stored_path)
    raise NotFoundError(
        f"Browsers cannot play .{item.file_type} files directly. Run AI Video Intelligence on this video once: "
        "it makes a playable copy and leaves the original unchanged."
    )
