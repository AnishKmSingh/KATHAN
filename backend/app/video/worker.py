"""The video-worker: takes queued video jobs from the database and runs them, one at a time.

    python -m app.video.worker

Jobs are claimed with SELECT ... FOR UPDATE SKIP LOCKED, so several workers can share one queue.
While a job runs, a heartbeat is written every few seconds. If a worker dies, its job's heartbeat
goes stale and another (or the restarted) worker takes it again and starts it over; results of the
interrupted run are removed first. After VIDEO_MAX_ATTEMPTS starts the job is marked failed.

The original video is opened read-only. Its SHA-256 is checked before and after the analysis.
"""

import logging
import os
import shutil
import signal
import socket
import threading
import time
import traceback
from datetime import timedelta
from pathlib import Path
from typing import Any

from sqlalchemy import delete, or_, select
from sqlalchemy.orm import Session

from app.core.config import get_settings
from app.db.base import utcnow
from app.db.session import get_sessionmaker
from app.models import EvidenceItem, VideoAppearance, VideoDetection, VideoJob, VideoWorkerStatus
from app.services import audit, storage
from app.video import media

log = logging.getLogger("kathan.video.worker")

POLL_SECONDS = 2.0
HEARTBEAT_SECONDS = 5.0
STALE_AFTER = timedelta(seconds=60)  # a running job whose heartbeat is older than this was interrupted


class Interrupted(Exception):
    """The worker is shutting down: put the job back in the queue."""


class Cancelled(Exception):
    """An investigator cancelled the job."""


class JobFailed(Exception):
    """A clear, expected reason the job cannot finish (shown to the investigator)."""


_stopping = threading.Event()


def _derived_dir(job: VideoJob) -> str:
    """Derived files of a job live with the case's files, so erasing a case erases them too."""
    return f"cases/{job.case_id}/video/{job.id}"


def _abs(relative: str) -> Path:
    return get_settings().storage_dir / relative


# ---- claiming and heartbeats -----------------------------------------------------


def claim(db: Session, name: str) -> VideoJob | None:
    job = db.scalar(
        select(VideoJob)
        .where(or_(VideoJob.status == "queued", (VideoJob.status == "running") & (VideoJob.heartbeat_at < utcnow() - STALE_AFTER)))
        .order_by(VideoJob.created_at)
        .with_for_update(skip_locked=True)
        .limit(1)
    )
    if not job:
        return None
    if job.cancel_requested:  # cancelled while its worker was down: do not start it again
        job.status, job.stage, job.finished_at = "cancelled", "cancelled", utcnow()
        _audit_end(db, job, f"video.{'analysis' if job.kind == 'analysis' else 'clip'}_cancelled")
        db.commit()
        return None
    resumed = job.status == "running"
    job.attempts += 1
    job.status, job.worker, job.heartbeat_at, job.error = "running", name, utcnow(), None
    job.started_at = job.started_at or utcnow()
    job.frames_read = job.frames_analysed = 0
    if resumed:
        log.warning("Job %s was interrupted (heartbeat stale); starting attempt %s", job.id, job.attempts)
    if job.attempts > get_settings().video_max_attempts:
        job.status, job.stage, job.finished_at = "failed", "failed", utcnow()
        job.error = f"The analysis was interrupted {job.attempts - 1} times and was stopped. Check the video-worker logs."
        _audit_end(db, job, "video.analysis_failed" if job.kind == "analysis" else "video.clip_failed")
        db.commit()
        return None
    db.commit()
    return job


class Heartbeat(threading.Thread):
    """Keeps the job's heartbeat fresh even during long FFmpeg steps, and notices cancellation."""

    def __init__(self, job_id: str) -> None:
        super().__init__(daemon=True)
        self.job_id = job_id
        self.done = threading.Event()
        self.cancelled = False

    def run(self) -> None:
        while not self.done.wait(HEARTBEAT_SECONDS):
            try:
                with get_sessionmaker()() as db:
                    job = db.get(VideoJob, self.job_id)
                    if not job:
                        self.cancelled = True
                        return
                    job.heartbeat_at = utcnow()
                    self.cancelled = job.cancel_requested
                    db.commit()
            except Exception:  # noqa: BLE001 - a missed heartbeat is retried; the job carries on
                log.exception("Heartbeat failed")


def _update(job_id: str, **fields: Any) -> None:
    with get_sessionmaker()() as db:
        job = db.get(VideoJob, job_id)
        if job:
            for key, value in fields.items():
                setattr(job, key, value)
            job.progress_at = utcnow()
            db.commit()


def _register(name: str, details: dict[str, Any], started: Any) -> None:
    with get_sessionmaker()() as db:
        row = db.get(VideoWorkerStatus, name)
        if row is None:
            row = VideoWorkerStatus(name=name, started_at=started, last_seen=utcnow(), details=details)
            db.add(row)
        row.started_at, row.last_seen, row.details = started, utcnow(), details
        db.commit()


# ---- the jobs ------------------------------------------------------------------------


def _check_hash(item: EvidenceItem, path: Path, when: str) -> bool:
    actual = media.sha256_file(path)
    if actual != item.sha256:
        raise JobFailed(
            f"The stored video no longer matches the SHA-256 recorded at upload ({when} analysis). "
            "Nothing was analysed. Use Verify integrity in the Evidence Vault and report this."
        )
    return True


def _tracker_for(job: VideoJob):  # noqa: ANN202
    from app.video.detector import YoloByteTrack
    from app.video.models import ensure

    s = job.settings
    return YoloByteTrack(
        ensure(s["model"]), image_size=s["image_size"], confidence=s["confidence"],
        track_frames=max(1, round(s["sample_fps"] * s["track_seconds"])), device=s.get("device", "cpu"),
    )


def _clear_results(db: Session, job: VideoJob) -> None:
    """Remove what an interrupted earlier attempt of this job wrote (derived data only)."""
    db.execute(delete(VideoDetection).where(VideoDetection.job_id == job.id))
    db.execute(delete(VideoAppearance).where(VideoAppearance.job_id == job.id))
    db.commit()
    folder = _abs(_derived_dir(job))
    root = (get_settings().storage_dir / "cases").resolve()
    if folder.exists() and root in folder.resolve().parents and folder.resolve().name == job.id:
        shutil.rmtree(folder)


def run_analysis(job_id: str, beat: Heartbeat) -> None:
    with get_sessionmaker()() as db:
        job = db.get(VideoJob, job_id)
        item = db.get(EvidenceItem, job.evidence_item_id)
        _clear_results(db, job)
        job.playback_path = None
        source = storage.absolute_path(item.stored_path)
        settings = dict(job.settings)
        db.commit()

    _update(job_id, stage="checking_integrity")
    _check_hash(item, source, "before")
    _update(job_id, hash_before_ok=True, stage="reading_video")
    info = media.probe(source)
    _update(job_id, video_info=info, frames_total=info.get("frame_count"), stage="loading_model")
    from app.video.pipeline import Progress, Settings, Stopped, analyse  # OpenCV and PyTorch: video-worker image only

    tracker = _tracker_for(job)

    def progress(p: Progress) -> None:
        if _stopping.is_set():
            raise Stopped("shutdown")
        if beat.cancelled:
            raise Stopped("cancelled")
        fields: dict[str, Any] = {"frames_read": p.frames_read, "frames_analysed": p.frames_analysed}
        if p.frames_total is not None:
            fields["frames_total"] = p.frames_total
        _update(job_id, **fields)

    _update(job_id, stage="detecting", stats={"detect_started_at": utcnow().isoformat()})
    try:
        result = analyse(
            source, tracker, Settings(sample_fps=settings["sample_fps"], gap_seconds=settings["gap_seconds"]),
            fps_hint=info.get("fps"), frames_total=info.get("frame_count"), on_progress=progress,
        )
    except Stopped as exc:
        raise (Cancelled() if str(exc) == "cancelled" else Interrupted()) from exc

    _update(job_id, stage="saving_results", frames_read=result.stats["frames_read"], frames_analysed=result.stats["frames_analysed"])
    with get_sessionmaker()() as db:
        job = db.get(VideoJob, job_id)
        base = _derived_dir(job)
        for number, seg in enumerate(result.segments, start=1):
            appearance = VideoAppearance(
                job_id=job.id, case_id=job.case_id, evidence_item_id=job.evidence_item_id, number=number,
                track_id=seg.track_id, category=seg.category, label=seg.label,
                start_seconds=seg.start.seconds, end_seconds=seg.end.seconds,
                start_frame=seg.start.frame_number, end_frame=seg.end.frame_number,
                detection_count=len(seg.boxes),
                max_confidence=max(b.confidence for b in seg.boxes),
                mean_confidence=round(sum(b.confidence for b in seg.boxes) / len(seg.boxes), 4),
                best_frame=seg.best.frame_number, best_seconds=seg.best.seconds,
                best_box=[round(v, 1) for v in seg.best.box],
            )
            db.add(appearance)
            db.flush()
            for kind in ("crop", "frame"):
                if data := seg.images.get(kind):
                    rel = f"{base}/{number:05d}_{kind}.jpg"
                    storage.save_bytes(data, rel)
                    setattr(appearance, f"{kind}_path", rel)
            db.add_all(
                VideoDetection(
                    job_id=job.id, appearance_id=appearance.id, track_id=b.track_id, frame_number=b.frame_number,
                    seconds=b.seconds, label=b.label, confidence=b.confidence,
                    x1=round(b.box[0], 1), y1=round(b.box[1], 1), x2=round(b.box[2], 1), y2=round(b.box[3], 1),
                )
                for b in seg.boxes
            )
        job.stats = {**result.stats, "model": tracker.describe(), "video": info}
        db.commit()

    if not media.browser_playable(info):
        _update(job_id, stage="preparing_playback")
        rel = f"{_derived_dir(job)}/playable.mp4"
        started = time.monotonic()
        media.make_playable_copy(source, _abs(rel), info)
        _update(job_id, playback_path=rel)
        with get_sessionmaker()() as db:
            job = db.get(VideoJob, job_id)
            job.stats = {**job.stats, "playable_copy_seconds": round(time.monotonic() - started, 1)}
            db.commit()

    _update(job_id, stage="verifying_original")
    _check_hash(item, source, "after")
    _update(job_id, hash_after_ok=True)


def run_clip(job_id: str, beat: Heartbeat) -> None:  # noqa: ARG001
    with get_sessionmaker()() as db:
        job = db.get(VideoJob, job_id)
        item = db.get(EvidenceItem, job.evidence_item_id)
        source = storage.absolute_path(item.stored_path)
        start, end = float(job.params["start"]), float(job.params["end"])
        rel = f"{_derived_dir(job)}/clip_{start:.1f}-{end:.1f}.mp4"
    _update(job_id, stage="checking_integrity")
    _check_hash(item, source, "before")
    _update(job_id, hash_before_ok=True, stage="reading_video")
    info = media.probe(source)
    _update(job_id, video_info=info, stage="preparing_clip")
    media.cut_clip(source, _abs(rel), start, end, info)
    _update(job_id, output_path=rel, output_sha256=media.sha256_file(_abs(rel)), stage="verifying_original")
    _check_hash(item, source, "after")
    _update(job_id, hash_after_ok=True)


def _audit_end(db: Session, job: VideoJob, action: str) -> None:
    item = db.get(EvidenceItem, job.evidence_item_id)
    label = item.label if item else "a video"
    what = "Clip extraction" if job.kind == "clip" else "Video analysis"
    outcome = {"completed": "completed", "failed": "failed", "cancelled": "was cancelled"}[job.status]
    details: dict[str, Any] = {"job_id": job.id, "kind": job.kind, "attempts": job.attempts, "evidence_code": item.evidence_code if item else None}
    if job.status == "completed" and job.kind == "analysis":
        s = job.stats
        details |= {k: s.get(k) for k in ("frames_analysed", "processing_seconds", "tracking_ids", "appearances")} | {"model": s.get("model", {}).get("weights")}
    if job.kind == "clip" and job.output_sha256:
        details |= {"clip_sha256": job.output_sha256, "start": job.params.get("start"), "end": job.params.get("end")}
    if job.error:
        details["error"] = job.error[:300]
    details["original_unchanged"] = bool(job.hash_before_ok and job.hash_after_ok) if job.status == "completed" else None
    audit.record(db, action=action, summary=f"{what} of {label} {outcome}", user=None, case_id=job.case_id,
                 entity_type="video_job", entity_id=job.id, details=details)


def process(job_id: str) -> None:
    beat = Heartbeat(job_id)
    beat.start()
    kind = "analysis"
    try:
        with get_sessionmaker()() as db:
            kind = db.get(VideoJob, job_id).kind
        (run_clip if kind == "clip" else run_analysis)(job_id, beat)
        status, error = "completed", None
    except Interrupted:
        status, error = "queued", None
    except Cancelled:
        status, error = "cancelled", None
    except (JobFailed, media.MediaError, FileNotFoundError) as exc:
        status, error = "failed", str(exc)
    except Exception as exc:  # noqa: BLE001 - any other error fails the job, with details in the log
        log.error("Job %s failed:\n%s", job_id, traceback.format_exc())
        status, error = "failed", f"Unexpected error: {type(exc).__name__}: {str(exc)[:300]}"
    finally:
        beat.done.set()

    with get_sessionmaker()() as db:
        job = db.get(VideoJob, job_id)
        if job is None:
            return
        if status == "queued":  # shutting down: hand the job back without using up an attempt
            job.status, job.stage, job.worker, job.attempts = "queued", "queued", None, max(0, job.attempts - 1)
            db.commit()
            return
        job.status, job.error, job.finished_at = status, error, utcnow()
        job.stage = status
        if status != "completed" and kind == "analysis":
            # Keep no half-finished results: an analysis is either complete or absent.
            db.commit()
            _clear_results(db, job)
            job = db.get(VideoJob, job_id)
        _audit_end(db, job, f"video.{'analysis' if kind == 'analysis' else 'clip'}_{status}")
        db.commit()
    log.info("Job %s %s%s", job_id, status, f": {error}" if error else "")


def main() -> None:
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s: %(message)s")
    settings = get_settings()
    name = settings.video_worker_name or socket.gethostname()
    started = utcnow()

    def stop(signum: int, _frame: Any) -> None:
        log.info("Signal %s: finishing up", signum)
        _stopping.set()

    signal.signal(signal.SIGTERM, stop)
    signal.signal(signal.SIGINT, stop)

    from app.video.detector import disable_ultralytics_telemetry
    from app.video.models import ensure

    disable_ultralytics_telemetry()
    weights = ensure()  # download the configured model once, if it is missing
    import torch
    import ultralytics

    details = {
        "device": settings.video_device, "model": weights.name, "cpus": os.cpu_count(),
        "ultralytics": ultralytics.__version__, "torch": torch.__version__, "sample_fps": settings.video_sample_fps,
    }
    log.info("Video worker %s ready: %s", name, details)
    last_seen = 0.0
    while not _stopping.is_set():
        if time.monotonic() - last_seen > 10:
            try:
                _register(name, details, started)
                last_seen = time.monotonic()
            except Exception:  # noqa: BLE001 - the database may be starting; try again
                log.exception("Could not reach the database")
                _stopping.wait(5)
                continue
        try:
            with get_sessionmaker()() as db:
                job = claim(db, name)
                job_id = job.id if job else None
        except Exception:  # noqa: BLE001 - e.g. the database restarting or migrations still running
            log.exception("Could not read the job queue")
            _stopping.wait(5)
            continue
        if job_id:
            log.info("Starting job %s", job_id)
            process(job_id)
            last_seen = 0.0
        else:
            _stopping.wait(POLL_SECONDS)
    log.info("Video worker stopped")


if __name__ == "__main__":
    main()
