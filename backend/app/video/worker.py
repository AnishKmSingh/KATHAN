"""The video-worker: takes queued video jobs from the database and runs them, one at a time.

    python -m app.video.worker

Jobs are claimed with SELECT ... FOR UPDATE SKIP LOCKED, so several workers can share one queue.
While a job runs, a heartbeat is written every few seconds. If a worker dies, its job's heartbeat
goes stale and another (or the restarted) worker takes it again and starts it over; results of the
interrupted run are removed first. After VIDEO_MAX_ATTEMPTS starts the job is marked failed.

The original video is opened read-only. Its SHA-256 is checked before and after the analysis.

Job kinds: "analysis" (detect and track), "clip" (cut a clip) and "faces" (find the faces of the
people an analysis tracked, for Find in CCTV). Between jobs the worker also turns reference
photographs (targets, and case people's profile photographs) into vectors.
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
from app.models import (
    EvidenceItem,
    Person,
    PersonFaceReference,
    VideoAppearance,
    VideoDetection,
    VideoEmbedding,
    VideoFace,
    VideoFaceTrack,
    VideoJob,
    VideoPlateRead,
    VideoTarget,
    VideoWorkerStatus,
)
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

ACTION = {"analysis": "video.analysis", "clip": "video.clip", "faces": "video.faces"}  # audit action prefix per job kind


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
        _audit_end(db, job, f"{ACTION.get(job.kind, 'video.analysis')}_cancelled")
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
        job.error = f"The job was interrupted {job.attempts - 1} times and was stopped. Check the video-worker logs."
        _audit_end(db, job, f"{ACTION.get(job.kind, 'video.analysis')}_failed")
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


_recognition: dict[str, Any] = {}  # loaded once per worker process: plate reader, embedder


def _recogniser(plate_ocr_frames: int | None = None):  # noqa: ANN202
    from app.video.recognition import DinoEmbedder, PlateReader, Recogniser

    models = get_settings().video_models_dir
    if "plates" not in _recognition:
        _recognition["plates"] = PlateReader(models)
    if "embedder" not in _recognition:
        _recognition["embedder"] = DinoEmbedder(models)
    return Recogniser(_recognition["plates"], _recognition["embedder"], plate_samples=plate_ocr_frames or get_settings().video_plate_ocr_frames)


def _clear_results(db: Session, job: VideoJob) -> None:
    """Remove what an interrupted earlier attempt of this job wrote (derived data only)."""
    db.execute(delete(VideoFace).where(VideoFace.job_id == job.id))
    db.execute(delete(VideoFaceTrack).where(VideoFaceTrack.job_id == job.id))
    db.execute(delete(VideoPlateRead).where(VideoPlateRead.job_id == job.id))
    db.execute(delete(VideoEmbedding).where(VideoEmbedding.job_id == job.id))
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
    recognition = settings.get("recognition") or {}
    recogniser = None
    if recognition:
        try:
            recogniser = _recogniser(recognition.get("plate_ocr_frames"))
        except Exception as exc:
            log.exception("Recognition models could not be loaded")
            raise JobFailed(
                "The number-plate and appearance models could not be loaded, so this analysis was not run. "
                "Check the video-worker logs, or turn recognition off (VIDEO_RECOGNITION=false) to run detection and tracking only."
            ) from exc

    def on_segment(seg: Any) -> None:
        """A vehicle has left the scene: read its plate and fingerprint it from its best crops."""
        if not seg.samples:
            return
        samples = [(seconds, frame, crop) for _, seconds, frame, crop in seg.samples]
        seg.recognised = recogniser(samples, read_plates=recognition.get("plates", True))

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
            source, tracker,
            Settings(sample_fps=settings["sample_fps"], gap_seconds=settings["gap_seconds"],
                     samples_per_track=recognition.get("samples_per_track", 0) if recognition else 0,
                     sample_categories=tuple(recognition.get("categories", ["vehicle"])),
                     # Jobs queued before moving-vehicle sampling existed keep their old behaviour.
                     plate_extra_frames=recognition.get("plate_extra_frames", 0) if recognition else 0,
                     sample_max_side=recognition.get("sample_max_side", 640) if recognition else 640),
            fps_hint=info.get("fps"), frames_total=info.get("frame_count"), on_progress=progress,
            on_segment=on_segment if recogniser else None,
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
            if seg.recognised is not None:
                _save_recognition(db, job, appearance, seg.recognised, f"{base}/{number:05d}")
        job.stats = {**result.stats, "model": tracker.describe(), "video": info}
        if recogniser:
            from app.video.recognition import describe

            job.stats["recognition"] = describe(recogniser.plate_reader, recogniser.embedder)
            consensus = [s.recognised.consensus for s in result.segments if s.recognised is not None and s.recognised.consensus]
            job.stats["plates_seen"] = sum(1 for c in consensus if c.reads)  # vehicles on which a plate was found
            job.stats["plates_read"] = sum(1 for c in consensus if c.text)  # ... and read as a registration number
            evidence = [c.evidence for c in consensus if c.reads]
            job.stats["plate_evidence"] = {k: evidence.count(k) for k in ("high", "possible", "uncertain", "insufficient")}
            job.stats["plates_recovered_across_frames"] = sum(1 for c in consensus if c.recovered)
            runs = [s.recognised.plate_stats for s in result.segments if s.recognised is not None and s.recognised.plate_stats]
            job.stats["plate_ocr_runs"] = sum(r["ocr_runs"] for r in runs)
            job.stats["plate_frames_searched"] = sum(r["samples_searched"] for r in runs)
            job.stats["plate_ocr_stopped_early"] = sum(1 for r in runs if r["stopped_early"])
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


def _save_recognition(db: Session, job: VideoJob, a: VideoAppearance, r: Any, stem: str) -> None:
    from app.video import plates
    from app.video.recognition import to_jpeg

    a.colour, a.colour_share = r.colour, r.colour_share
    for seconds, frame, vector in r.embeddings:
        db.add(VideoEmbedding(job_id=job.id, appearance_id=a.id, model=_recognition["embedder"].name, frame_number=frame,
                              seconds=seconds, vector=vector.astype("float32").tobytes()))
    if r.consensus is None:
        return  # plates were not read for this kind of object
    c = r.consensus
    a.plate_status, a.plate_text, a.plate_partial = c.status, c.text, c.partial
    a.plate_reads, a.plate_support, a.plate_corrections = c.reads, c.support, (c.corrections if c.text else None)
    a.plate_confidence = c.confidence if c.text else None
    a.plate_alternatives = c.alternatives or None
    f = c.fusion
    a.plate_evidence = c.evidence
    if f is not None:
        a.plate_masked = f.masked
        a.plate_frames, a.plate_frames_with_plate = f.frames, f.frames_with_plate
        a.plate_agreement = f.agreement if f.positions else None
        a.plate_characters = [p.as_dict() for p in f.positions] or None
    a.plate_recovered = c.recovered
    if r.plate_reads:
        a.plate_detector_confidence = round(sum(x[2].detector_confidence for x in r.plate_reads) / len(r.plate_reads), 4)
    best = None
    for i, (seconds, frame, read, parsed) in enumerate(r.plate_reads):
        crop_rel = f"{stem}_plate_{i:02d}.jpg"
        storage.save_bytes(to_jpeg(read.crop), crop_rel)
        used = bool(parsed and f is not None and f.layout and plates.layout(parsed.text) == f.layout)
        db.add(VideoPlateRead(job_id=job.id, appearance_id=a.id, frame_number=frame, seconds=seconds, raw=read.raw[:120],
                              text=parsed.text if parsed else None, corrections=parsed.corrections if parsed else None,
                              ocr_confidence=read.ocr_confidence, detector_confidence=read.detector_confidence,
                              sharpness=getattr(read, "sharpness", None), contrast=getattr(read, "contrast", None),
                              quality=getattr(read, "quality", None), variant=getattr(read, "variant", None),
                              used=used, crop_path=crop_rel))
        # The plate image shown to the investigator: the most confident read of the agreed number
        # (or, with no agreed number, the most confident plate the detector found).
        agrees = parsed is not None and parsed.text == c.text
        rank = (agrees, read.ocr_confidence * read.detector_confidence)
        if best is None or rank > best[0]:
            best = (rank, seconds, read)
    if best:
        rel = f"{stem}_plate.jpg"
        storage.save_bytes(to_jpeg(best[2].crop), rel)
        a.plate_crop_path, a.plate_seconds = rel, best[1]


# ---- reference photographs of targets ------------------------------------------------


def process_target(db: Session, target: VideoTarget) -> None:
    """Find the object in a target's reference photograph, fingerprint it and read any plate on it."""
    import cv2

    from app.video.detector import detect_objects
    from app.video.labels import DETECTED_CLASSES
    from app.video.models import ensure
    from app.video.recognition import colour_of, to_jpeg
    from app.video import plates

    wanted = {"vehicle": {lbl for cat, lbl in DETECTED_CLASSES.values() if cat == "vehicle"}, "person": {"person"}}.get(target.kind)
    image = cv2.imread(str(storage.absolute_path(target.reference_path)))
    if image is None:
        raise JobFailed("The reference photograph could not be read.")
    found = detect_objects(ensure(get_settings().video_model), image, image_size=960, confidence=0.25)
    found = [f for f in found if wanted is None or f[0] in wanted]
    h, w = image.shape[:2]
    if found:
        label, _, box = max(found, key=lambda f: (f[2][2] - f[2][0]) * (f[2][3] - f[2][1]) * f[1])
        x1, y1, x2, y2 = box
        mx, my = (x2 - x1) * 0.05, (y2 - y1) * 0.05
        crop = image[max(0, int(y1 - my)) : min(h, int(y2 + my)), max(0, int(x1 - mx)) : min(w, int(x2 + mx))]
        target.reference_box, target.reference_label = [round(v, 1) for v in box], label
    else:  # nothing recognised: use the whole photograph (it may already be a close crop)
        crop = image
        target.reference_box, target.reference_label = None, None
    recogniser = _recogniser()
    target.reference_vector = recogniser.embedder.embed([crop])[0].astype("float32").tobytes()
    target.reference_model = recogniser.embedder.name
    target.reference_colour = colour_of(crop)[0] if target.kind == "vehicle" else None
    target.reference_plate = None
    if target.kind == "vehicle":
        reads = [plates.Read(r.raw, r.ocr_confidence, r.detector_confidence) for r in recogniser.plate_reader.read(crop)]
        c = plates.consensus(reads)
        target.reference_plate = c.text
    rel = f"cases/{target.case_id}/video_targets/{target.id}/reference_object.jpg"
    storage.save_bytes(to_jpeg(crop), rel)
    target.reference_crop_path = rel


def claim_target(name: str) -> bool:
    """Process one waiting reference photograph, if any. The row stays locked while it is processed,
    so if the worker dies the lock is released and the photograph is processed again later."""
    with get_sessionmaker()() as db:
        target = db.scalar(
            select(VideoTarget).where(VideoTarget.reference_status == "pending").order_by(VideoTarget.created_at)
            .with_for_update(skip_locked=True).limit(1)
        )
        if not target:
            return False
        log.info("Processing reference photograph of target %s", target.id)
        try:
            process_target(db, target)
            target.reference_status, target.reference_error = "ready", None
        except Exception as exc:  # noqa: BLE001 - reported on the target, the worker carries on
            log.error("Reference photograph of target %s failed:\n%s", target.id, traceback.format_exc())
            target.reference_status = "failed"
            target.reference_error = str(exc)[:300] if isinstance(exc, JobFailed) else f"Unexpected error: {type(exc).__name__}"
        target.reference_processed_at = utcnow()
        details = {"kind": target.kind, "status": target.reference_status, "object_found": target.reference_label,
                   "plate_read_in_photo": target.reference_plate, "worker": name}
        audit.record(db, action="video.target_reference_processed",
                     summary=f"Reference photograph of target '{target.title}' {'analysed' if target.reference_status == 'ready' else 'could not be analysed'}",
                     user=None, case_id=target.case_id, entity_type="video_target", entity_id=target.id, details=details)
        db.commit()
        return True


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


# ---- faces (Find in CCTV) -------------------------------------------------------------


_faces: dict[str, Any] = {}  # face models, loaded once per worker process (per minimum face size)


def _face_model(min_face_px: int | None = None):  # noqa: ANN202
    from app.video.faces import YuNetSFace
    from app.video.models import ensure_faces

    min_px = int(min_face_px or get_settings().video_face_min_px)
    key = f"min{min_px}"
    if key not in _faces:
        _faces[key] = YuNetSFace(ensure_faces().parent, min_face_px=min_px)
    return _faces[key]


def _queue_faces(db: Session, analysis: VideoJob) -> None:
    """An analysis has completed: index the faces of the people it tracked."""
    from app.services.video_faces import new_face_job

    job = new_face_job(db, analysis, analysis.requested_by_id)
    item = db.get(EvidenceItem, analysis.evidence_item_id)
    audit.record(db, action="video.faces_requested", summary=f"Face indexing of {item.label if item else 'a video'} queued after its analysis",
                 user=None, case_id=job.case_id, entity_type="video_job", entity_id=job.id,
                 details={"analysis_job_id": analysis.id, "automatic": True, **job.settings})


def _face_plan(db: Session, analysis_id: str, fps: float) -> tuple[dict[int, list[tuple[str, float, tuple]]], dict[str, int]]:
    """Which frames to read, and which person boxes to look in on each.

    The analysis stored a box for every analysed frame of every track. For each track, per slot of
    1/fps seconds, the box nearest the slot's time is used: about `fps` checks per second of track.
    """
    rows = db.execute(
        select(VideoDetection.appearance_id, VideoDetection.frame_number, VideoDetection.seconds,
               VideoDetection.x1, VideoDetection.y1, VideoDetection.x2, VideoDetection.y2)
        .join(VideoAppearance, VideoAppearance.id == VideoDetection.appearance_id)
        .where(VideoDetection.job_id == analysis_id, VideoAppearance.category == "person")
    ).all()
    chosen: dict[tuple[str, int], tuple[float, Any]] = {}
    for row in rows:
        slot = round(row.seconds * fps)
        distance = abs(row.seconds - slot / fps)
        key = (row.appearance_id, slot)
        if key not in chosen or distance < chosen[key][0]:
            chosen[key] = (distance, row)
    plan: dict[int, list[tuple[str, float, tuple]]] = {}
    for _, row in chosen.values():
        plan.setdefault(row.frame_number, []).append((row.appearance_id, row.seconds, (row.x1, row.y1, row.x2, row.y2)))
    numbers = dict(db.execute(
        select(VideoAppearance.id, VideoAppearance.number).where(VideoAppearance.job_id == analysis_id, VideoAppearance.category == "person")
    ).all())
    return plan, numbers


def run_faces(job_id: str, beat: Heartbeat) -> None:
    import cv2

    from app.video.faces import TrackFaces, to_jpeg

    with get_sessionmaker()() as db:
        job = db.get(VideoJob, job_id)
        item = db.get(EvidenceItem, job.evidence_item_id)
        _clear_results(db, job)
        analysis = db.get(VideoJob, (job.params or {}).get("analysis_job_id"))
        if not analysis or analysis.kind != "analysis" or analysis.status != "completed" or analysis.evidence_item_id != job.evidence_item_id:
            raise JobFailed("The video analysis these faces belong to is missing or did not complete. Run the analysis again.")
        settings = dict(job.settings)
        plan, numbers = _face_plan(db, analysis.id, float(settings["sample_fps"]))
        analysis_id = analysis.id
        source = storage.absolute_path(item.stored_path)
        base = _derived_dir(job)

    _update(job_id, stage="checking_integrity")
    _check_hash(item, source, "before")
    _update(job_id, hash_before_ok=True, stage="loading_model")
    try:
        model = _face_model(settings["min_face_px"])
    except Exception as exc:
        log.exception("Face models could not be loaded")
        raise JobFailed("The face models could not be loaded, so faces were not indexed. Check the video-worker logs.") from exc

    tracks = {appearance_id: TrackFaces(int(settings["faces_per_track"])) for appearance_id in numbers}
    wanted = sorted(plan)
    info = analysis.video_info or {}
    _update(job_id, stage="finding_faces", frames_total=info.get("frame_count"),
            stats={"detect_started_at": utcnow().isoformat(), "analysis_job_id": analysis_id})
    started, cpu_started = time.monotonic(), time.process_time()
    last_report = started
    frames_checked = 0
    cap = cv2.VideoCapture(str(source), cv2.CAP_FFMPEG)  # the same decoder and frame count as the analysis
    if not cap.isOpened():
        raise JobFailed("OpenCV could not open the video.")
    try:
        frame_no, position = -1, 0
        while position < len(wanted) and cap.grab():
            frame_no += 1
            now = time.monotonic()
            if now - last_report >= 2.0:
                last_report = now
                if _stopping.is_set():
                    raise Interrupted()
                if beat.cancelled:
                    raise Cancelled()
                _update(job_id, frames_read=frame_no, frames_analysed=frames_checked)
            if frame_no != wanted[position]:
                continue
            position += 1
            ok, frame = cap.retrieve()
            if not ok or frame is None:
                continue
            frames_checked += 1
            for appearance_id, seconds, box in plan[frame_no]:
                face, reason = model.faces_in_person(frame, box)
                tracks[appearance_id].add(frame_no, seconds, face, reason)
    finally:
        cap.release()
    processing = time.monotonic() - started
    cpu = time.process_time() - cpu_started

    _update(job_id, stage="saving_results", frames_read=frame_no + 1, frames_analysed=frames_checked)
    with get_sessionmaker()() as db:
        job = db.get(VideoJob, job_id)
        for appearance_id, t in tracks.items():
            db.add(VideoFaceTrack(job_id=job.id, appearance_id=appearance_id, frames_checked=t.frames_checked, faces_found=t.faces_found,
                                  faces_too_small=t.too_small, faces_kept=len(t.best), largest_face_px=t.largest_px))
            for rank, (frame_number, seconds, face) in enumerate(t.best, start=1):
                rel = f"{base}/faces/{numbers[appearance_id]:05d}_{rank}.jpg"
                storage.save_bytes(to_jpeg(face.crop), rel)
                db.add(VideoFace(job_id=job.id, appearance_id=appearance_id, frame_number=frame_number, seconds=seconds, box=list(face.box),
                                 width_px=face.width_px, detector_score=face.score, frontal=face.frontal, sharpness=face.sharpness,
                                 quality=face.quality, model=model.name, vector=face.vector.astype("float32").tobytes(), crop_path=rel))
        duration = float(info.get("duration_seconds") or 0)
        job.stats = {
            **(job.stats or {}),
            "analysis_job_id": analysis_id,
            "person_tracks": len(tracks),
            "tracks_with_usable_face": sum(1 for t in tracks.values() if t.best),
            "tracks_without_usable_face": sum(1 for t in tracks.values() if not t.best),
            "faces_kept": sum(len(t.best) for t in tracks.values()),
            "faces_found": sum(t.faces_found for t in tracks.values()),
            "faces_too_small": sum(t.too_small for t in tracks.values()),
            "person_boxes_checked": sum(t.frames_checked for t in tracks.values()),
            "frames_checked": frames_checked,
            "processing_seconds": round(processing, 1),
            "cpu_seconds": round(cpu, 1),
            "video_seconds": duration or None,
            # Measured on this machine: wall-clock seconds of face indexing per minute of video.
            "seconds_per_video_minute": round(processing / (duration / 60), 2) if duration else None,
            "model": model.describe(),
            "cpus": os.cpu_count(),
        }
        db.commit()

    _update(job_id, stage="verifying_original")
    _check_hash(item, source, "after")
    _update(job_id, hash_after_ok=True)


def process_face_reference(db: Session, ref: PersonFaceReference) -> None:
    """Find the face in a case person's profile photograph and make its vector."""
    import cv2

    from app.video.faces import to_jpeg

    person = db.get(Person, ref.person_id)
    if not person or not person.photo_path or person.photo_sha256 != ref.photo_sha256:
        raise JobFailed("The photograph was changed or removed before it could be processed.")
    image = cv2.imread(str(storage.absolute_path(person.photo_path)))
    if image is None:
        raise JobFailed("The photograph could not be read.")
    model = _face_model()
    faces, reason = model.faces_in_photo(image)
    ref.faces_in_photo = len(faces)
    if reason == "none":
        raise JobFailed("No face was found in the photograph. Use a clear photograph of the face.")
    face = faces[0]
    ref.face_box, ref.face_width_px, ref.quality = list(face.box), face.width_px, face.quality
    if reason == "too_small":
        raise JobFailed(f"The face in the photograph is {face.width_px:.0f} pixels wide, below the {model.min_face_px}-pixel minimum. Use a closer or larger photograph.")
    ref.vector, ref.model = face.vector.astype("float32").tobytes(), model.name
    rel = f"cases/{ref.case_id}/photos/{ref.person_id}_face_{ref.photo_sha256[:16]}.jpg"
    storage.save_bytes(to_jpeg(face.crop), rel)
    ref.crop_path = rel


def claim_face_reference(name: str) -> bool:
    """Process one waiting profile photograph, if any (same locking as claim_target)."""
    with get_sessionmaker()() as db:
        ref = db.scalar(
            select(PersonFaceReference).where(PersonFaceReference.status == "pending").order_by(PersonFaceReference.created_at)
            .with_for_update(skip_locked=True).limit(1)
        )
        if not ref:
            return False
        log.info("Processing the face in the photograph of person %s", ref.person_id)
        try:
            process_face_reference(db, ref)
            ref.status, ref.error = "ready", None
        except Exception as exc:  # noqa: BLE001 - reported on the reference, the worker carries on
            if not isinstance(exc, JobFailed):
                log.error("Face reference of person %s failed:\n%s", ref.person_id, traceback.format_exc())
            ref.status, ref.vector = "failed", None
            ref.error = str(exc)[:300] if isinstance(exc, JobFailed) else f"Unexpected error: {type(exc).__name__}"
        ref.processed_at = utcnow()
        person = db.get(Person, ref.person_id)
        audit.record(
            db, action="person.face_reference_processed",
            summary=f"Face in the photograph of {person.name if person else 'a person'} {'found' if ref.status == 'ready' else 'could not be used'} for Find in CCTV",
            user=None, case_id=ref.case_id, entity_type="person", entity_id=ref.person_id,
            details={"status": ref.status, "photo_sha256": ref.photo_sha256, "faces_in_photo": ref.faces_in_photo,
                     "face_width_px": ref.face_width_px, "error": ref.error, "worker": name},
        )
        db.commit()
        return True


def _audit_end(db: Session, job: VideoJob, action: str) -> None:
    item = db.get(EvidenceItem, job.evidence_item_id)
    label = item.label if item else "a video"
    what = {"clip": "Clip extraction", "faces": "Face indexing"}.get(job.kind, "Video analysis")
    outcome = {"completed": "completed", "failed": "failed", "cancelled": "was cancelled"}[job.status]
    details: dict[str, Any] = {"job_id": job.id, "kind": job.kind, "attempts": job.attempts, "evidence_code": item.evidence_code if item else None}
    if job.status == "completed" and job.kind == "analysis":
        s = job.stats
        details |= {k: s.get(k) for k in ("frames_analysed", "processing_seconds", "tracking_ids", "appearances")} | {"model": s.get("model", {}).get("weights")}
    if job.status == "completed" and job.kind == "faces":
        s = job.stats
        details |= {k: s.get(k) for k in ("analysis_job_id", "person_tracks", "tracks_with_usable_face", "faces_kept",
                                           "faces_too_small", "frames_checked", "processing_seconds")}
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
        {"clip": run_clip, "faces": run_faces}.get(kind, run_analysis)(job_id, beat)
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
        if status != "completed" and kind in ("analysis", "faces"):
            # Keep no half-finished results: an analysis is either complete or absent.
            db.commit()
            _clear_results(db, job)
            job = db.get(VideoJob, job_id)
        _audit_end(db, job, f"{ACTION.get(kind, 'video.analysis')}_{status}")
        if status == "completed" and kind == "analysis" and get_settings().video_faces:
            _queue_faces(db, job)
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
        "recognition": False,
    }
    if settings.video_recognition:
        try:
            r = _recogniser()  # loads (and the first time downloads) the plate and appearance models
            from app.video.recognition import describe

            details["recognition"] = describe(r.plate_reader, r.embedder)
        except Exception:  # noqa: BLE001 - detection and tracking still work; recognition is reported as off
            log.exception("Recognition models could not be loaded; analyses will run without plates and appearance search")
    details["faces"] = False
    if settings.video_faces:
        try:
            details["faces"] = _face_model().describe()  # downloads YuNet and SFace once (checked by SHA-256)
        except Exception:  # noqa: BLE001 - the rest still works; face indexing jobs will fail with a clear message
            log.exception("Face models could not be loaded; Find in CCTV (faces) is unavailable")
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
            continue
        try:
            if claim_target(name):
                continue
            if settings.video_faces and claim_face_reference(name):
                continue
        except Exception:  # noqa: BLE001 - e.g. the database restarting
            log.exception("Could not process reference photographs")
        _stopping.wait(POLL_SECONDS)
    log.info("Video worker stopped")


if __name__ == "__main__":
    main()
