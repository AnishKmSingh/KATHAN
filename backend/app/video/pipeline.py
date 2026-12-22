"""Read a video frame by frame, detect and track people and vehicles, group them into appearances.

Used by the worker (for evidence) and by the benchmark script (for test datasets). It knows nothing
about the database. The video is decoded incrementally; it is never loaded into memory at once.
"""

import resource
import time
from collections.abc import Callable
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

import cv2
import numpy as np

from app.video.detector import Tracker
from app.video.segments import Box, Segment, SegmentBuilder, box_score


class Stopped(Exception):
    """The job was cancelled or the worker is shutting down."""


@dataclass
class Settings:
    sample_fps: float = 5.0
    gap_seconds: float = 2.0
    skip_identical: bool = True  # reuse the last result for a frame identical to the previous analysed one
    min_boxes: int = 2
    # Recognition (stage 2): keep this many of the best crops of each tracked object in these
    # categories and hand finished segments to `on_segment`. 0 = off (stage 1 behaviour).
    samples_per_track: int = 0
    sample_categories: tuple[str, ...] = ("vehicle",)
    sample_max_side: int = 640


@dataclass
class Progress:
    frames_read: int
    frames_analysed: int
    frames_total: int | None
    elapsed: float


@dataclass
class Result:
    segments: list[Segment]
    dropped_segments: int
    stats: dict[str, Any] = field(default_factory=dict)
    boxes: list[Box] = field(default_factory=list)  # every tracked box, in frame order (for evaluation)


def _jpeg(image: np.ndarray, quality: int = 85) -> bytes:
    ok, buf = cv2.imencode(".jpg", image, [cv2.IMWRITE_JPEG_QUALITY, quality])
    if not ok:
        raise RuntimeError("Could not encode a thumbnail.")
    return buf.tobytes()


def _images(frame: np.ndarray, box: Box) -> dict[str, bytes]:
    """A crop of the object (with some margin) and the whole frame, scaled down, with the box drawn on it."""
    h, w = frame.shape[:2]
    x1, y1, x2, y2 = box.box
    mx, my = (x2 - x1) * 0.15, (y2 - y1) * 0.15
    cx1, cy1 = max(0, int(x1 - mx)), max(0, int(y1 - my))
    cx2, cy2 = min(w, int(x2 + mx)), min(h, int(y2 + my))
    crop = frame[cy1:cy2, cx1:cx2]
    if crop.size and max(crop.shape[:2]) < 160:  # tiny objects: enlarge so the thumbnail is visible
        scale = 160 / max(crop.shape[:2])
        crop = cv2.resize(crop, None, fx=scale, fy=scale, interpolation=cv2.INTER_CUBIC)
    scale = min(1.0, 960 / w)
    shown = cv2.resize(frame, None, fx=scale, fy=scale, interpolation=cv2.INTER_AREA) if scale < 1 else frame.copy()
    thickness = max(2, int(round(3 * scale * w / 960)))
    cv2.rectangle(shown, (int(x1 * scale), int(y1 * scale)), (int(x2 * scale), int(y2 * scale)), (148, 133, 13), thickness)
    return {"crop": _jpeg(crop) if crop.size else b"", "frame": _jpeg(shown, 80)}


def _sample_crop(frame: np.ndarray, box: Box, max_side: int) -> np.ndarray:
    """The object with a small margin, at most `max_side` pixels on its longer side (for recognition)."""
    h, w = frame.shape[:2]
    x1, y1, x2, y2 = box.box
    mx, my = (x2 - x1) * 0.05, (y2 - y1) * 0.05
    crop = frame[max(0, int(y1 - my)) : min(h, int(y2 + my)), max(0, int(x1 - mx)) : min(w, int(x2 + mx))]
    if crop.size and max(crop.shape[:2]) > max_side:
        scale = max_side / max(crop.shape[:2])
        crop = cv2.resize(crop, None, fx=scale, fy=scale, interpolation=cv2.INTER_AREA)
    return crop.copy()


def _signature(frame: np.ndarray) -> np.ndarray:
    small = cv2.resize(frame, (320, max(1, round(320 * frame.shape[0] / frame.shape[1]))), interpolation=cv2.INTER_AREA)
    return cv2.cvtColor(small, cv2.COLOR_BGR2GRAY)


def _peak_rss_mb() -> float:
    # Linux reports kilobytes.
    return round(resource.getrusage(resource.RUSAGE_SELF).ru_maxrss / 1024, 1)


def analyse(
    path: Path,
    tracker: Tracker,
    settings: Settings,
    *,
    fps_hint: float | None = None,
    frames_total: int | None = None,
    on_progress: Callable[[Progress], None] | None = None,
    progress_every: float = 2.0,
    keep_boxes: bool = False,
    on_segment: Callable[[Segment], None] | None = None,
) -> Result:
    """Analyse every Nth frame (N from sample_fps). `on_progress` may raise Stopped to end early.

    `on_segment` is called once for every appearance that will be kept, as soon as its track has
    been gone for longer than the gap (so its sample crops can be recognised and then freed).
    """
    cap = cv2.VideoCapture(str(path), cv2.CAP_FFMPEG)
    if not cap.isOpened():
        raise RuntimeError("OpenCV could not open the video.")
    try:
        fps = fps_hint or cap.get(cv2.CAP_PROP_FPS) or 0.0
        if not frames_total:
            counted = int(cap.get(cv2.CAP_PROP_FRAME_COUNT) or 0)
            frames_total = counted if counted > 0 else None
        step = max(1, round(fps / settings.sample_fps)) if fps > 0 else 1
        width, height = int(cap.get(cv2.CAP_PROP_FRAME_WIDTH)), int(cap.get(cv2.CAP_PROP_FRAME_HEIGHT))
        builder = SegmentBuilder(settings.gap_seconds, float(width * height))

        started = time.monotonic()
        cpu_started = time.process_time()
        last_report = started
        frame_no = -1
        analysed = reused = 0
        detector_seconds = 0.0
        pts_fallbacks = 0
        last_seconds = -1.0
        previous_sig: np.ndarray | None = None
        previous_tracks: list[tuple[int, str, float, tuple[float, float, float, float]]] = []
        all_boxes: list[Box] = []
        box_count = 0
        track_ids: set[int] = set()
        recognition_seconds = 0.0
        recognised = 0

        def hand_over(segments: list[Segment]) -> None:
            nonlocal recognition_seconds, recognised
            for seg in segments:
                if on_segment and SegmentBuilder.keeps(seg, settings.min_boxes):
                    t = time.perf_counter()
                    on_segment(seg)
                    recognition_seconds += time.perf_counter() - t
                    recognised += 1
                seg.samples = []  # free the crops

        while cap.grab():
            frame_no += 1
            now = time.monotonic()
            if on_progress and now - last_report >= progress_every:
                last_report = now
                on_progress(Progress(frame_no, analysed, frames_total, now - started))
            if frame_no % step:
                continue
            ok, frame = cap.retrieve()
            if not ok or frame is None:
                continue
            # The frame's own presentation time, relative to the first frame. If the file has no usable
            # timestamps, fall back to frame number / frame rate (and count how often that happened).
            seconds = cap.get(cv2.CAP_PROP_POS_MSEC) / 1000.0
            if (seconds <= last_seconds or (seconds == 0 and frame_no > 0)) and fps > 0:
                seconds = frame_no / fps
                pts_fallbacks += 1
            last_seconds = seconds

            sig = _signature(frame) if settings.skip_identical else None
            if sig is not None and previous_sig is not None and sig.shape == previous_sig.shape and int(cv2.absdiff(sig, previous_sig).max()) <= 2:
                tracks = previous_tracks  # nothing changed: the same objects in the same places
                reused += 1
            else:
                t0 = time.perf_counter()
                tracks = tracker.update(frame)
                detector_seconds += time.perf_counter() - t0
            previous_sig, previous_tracks = sig, tracks
            analysed += 1

            for track_id, label, confidence, xyxy in tracks:
                box = Box(track_id, frame_no, round(seconds, 3), label, round(confidence, 4), xyxy)
                track_ids.add(track_id)
                box_count += 1
                if keep_boxes:
                    all_boxes.append(box)
                segment, improved = builder.add(box)
                if improved:
                    segment.images = _images(frame, box)
                keep = settings.samples_per_track if segment.category in settings.sample_categories else 0
                score = box_score(box, builder.frame_area)
                if segment.wants_sample(score, keep):
                    segment.add_sample(score, box.seconds, frame_no, _sample_crop(frame, box, settings.sample_max_side), keep)
            if settings.samples_per_track:
                hand_over(builder.ready(seconds))

        if settings.samples_per_track:
            hand_over(builder.pending())
        elapsed = time.monotonic() - started
        if on_progress:
            on_progress(Progress(frame_no + 1, analysed, frames_total, elapsed))
        segments, dropped = builder.finish(min_boxes=settings.min_boxes)
        stats = {
            "frames_read": frame_no + 1,
            "frames_total_reported": frames_total,
            "frames_analysed": analysed,
            "frames_reused_identical": reused,
            "sample_every_n_frames": step,
            "sample_fps": settings.sample_fps,
            "source_fps": round(fps, 3) if fps else None,
            "frame_width": width,
            "frame_height": height,
            "processing_seconds": round(elapsed, 2),
            "detector_seconds": round(detector_seconds, 2),
            "cpu_seconds": round(time.process_time() - cpu_started, 2),
            "frames_read_per_second": round((frame_no + 1) / elapsed, 2) if elapsed else None,
            "frames_analysed_per_second": round(analysed / elapsed, 2) if elapsed else None,
            "peak_memory_mb": _peak_rss_mb(),
            "tracked_boxes": box_count,
            "tracking_ids": len(track_ids),
            "appearances": len(segments),
            "appearances_dropped_too_brief": dropped,
            "timestamps_from_frame_index": pts_fallbacks,
        }
        if settings.samples_per_track:
            stats |= {"recognition_seconds": round(recognition_seconds, 2), "appearances_recognised": recognised,
                      "samples_per_track": settings.samples_per_track, "sample_categories": list(settings.sample_categories)}
        return Result(segments, dropped, stats, all_boxes)
    finally:
        cap.release()
