"""Accuracy metrics against ground truth that people annotated. Pure Python (no OpenCV).

Ground truth and predictions are kept apart: ground truth is read from its own file and never written.
Two kinds of ground truth are supported:

1. MOTChallenge `gt.txt` (MOT16/MOT17/MOT20): a box for every person in every frame.
   frame, id, x, y, w, h, consider(0/1), class, visibility  — frames counted from 1.
   Gives frame-level person detection precision / recall / F1 on the frames KATHAN analysed.

2. An event list (CSV) for real CCTV footage, e.g. from the mentors:
   category,label,start_seconds,end_seconds,note
   person,,63.0,71.5,man in red shirt enters
   vehicle,car,120,128,white car leaves gate
   Gives how many annotated events were found (recall), and when the list is complete
   ("exhaustive"), how many reported appearances match an annotated event (precision).
"""

import csv
from collections import defaultdict
from dataclasses import dataclass
from pathlib import Path
from typing import Any

# MOT classes: 1 pedestrian. Boxes of these classes are neither required nor counted as false positives.
MOT_PEDESTRIAN = 1
MOT_IGNORE_CLASSES = {2, 7, 8, 12}  # person on vehicle, static person, distractor, reflection


def iou(a: tuple[float, float, float, float], b: tuple[float, float, float, float]) -> float:
    ix = max(0.0, min(a[2], b[2]) - max(a[0], b[0]))
    iy = max(0.0, min(a[3], b[3]) - max(a[1], b[1]))
    inter = ix * iy
    union = (a[2] - a[0]) * (a[3] - a[1]) + (b[2] - b[0]) * (b[3] - b[1]) - inter
    return inter / union if union > 0 else 0.0


def prf(tp: int, fp: int, fn: int) -> dict[str, float | None]:
    precision = tp / (tp + fp) if tp + fp else None
    recall = tp / (tp + fn) if tp + fn else None
    f1 = 2 * precision * recall / (precision + recall) if precision and recall else None
    return {"precision": _r(precision), "recall": _r(recall), "f1": _r(f1)}


def _r(v: float | None) -> float | None:
    return round(v, 4) if v is not None else None


@dataclass
class GtBox:
    frame: int  # 0-based, like KATHAN's frame numbers
    track: int
    box: tuple[float, float, float, float]
    required: bool  # False: matching it is neither a hit nor a false positive


def read_mot(path: Path, min_visibility: float = 0.0) -> dict[int, list[GtBox]]:
    frames: dict[int, list[GtBox]] = defaultdict(list)
    with path.open() as f:
        for row in csv.reader(f):
            if len(row) < 7:
                continue
            frame, track, x, y, w, h, consider = int(float(row[0])), int(float(row[1])), *map(float, row[2:6]), int(float(row[6]))
            cls = int(float(row[7])) if len(row) > 7 else MOT_PEDESTRIAN
            vis = float(row[8]) if len(row) > 8 else 1.0
            if cls != MOT_PEDESTRIAN and cls not in MOT_IGNORE_CLASSES:
                continue  # vehicles etc. in MOT files are not person ground truth
            required = consider == 1 and cls == MOT_PEDESTRIAN and vis >= min_visibility
            frames[frame - 1].append(GtBox(frame - 1, track, (x, y, x + w, y + h), required))
    return frames


def mot_detection_metrics(
    predictions: list[tuple[int, str, float, tuple[float, float, float, float]]],
    gt: dict[int, list[GtBox]],
    analysed_frames: set[int],
    iou_threshold: float = 0.5,
) -> dict[str, Any]:
    """predictions: (frame, label, confidence, box). Only person predictions and only analysed frames count."""
    by_frame: dict[int, list[tuple[float, tuple[float, float, float, float]]]] = defaultdict(list)
    for frame, label, conf, box in predictions:
        if label == "person":
            by_frame[frame].append((conf, box))
    tp = fp = fn = 0
    for frame in sorted(analysed_frames):
        truth = gt.get(frame, [])
        used = [False] * len(truth)
        for conf, box in sorted(by_frame.get(frame, []), key=lambda p: -p[0]):
            best, best_i = 0.0, -1
            for i, g in enumerate(truth):
                if not used[i]:
                    v = iou(box, g.box)
                    if v > best:
                        best, best_i = v, i
            if best >= iou_threshold:
                used[best_i] = True
                if truth[best_i].required:
                    tp += 1
            else:
                fp += 1
        fn += sum(1 for i, g in enumerate(truth) if g.required and not used[i])
    return {"frames_evaluated": len(analysed_frames), "iou_threshold": iou_threshold, "true_positives": tp,
            "false_positives": fp, "missed": fn, **prf(tp, fp, fn)}


@dataclass
class Event:
    category: str
    label: str
    start: float
    end: float
    note: str


def read_events(path: Path) -> list[Event]:
    with path.open(newline="") as f:
        return [
            Event(r["category"].strip(), (r.get("label") or "").strip(), float(r["start_seconds"]), float(r["end_seconds"]), (r.get("note") or "").strip())
            for r in csv.DictReader(f)
        ]


def event_metrics(
    appearances: list[tuple[str, str, float, float]], events: list[Event], tolerance: float = 1.0, exhaustive: bool = False
) -> dict[str, Any]:
    """appearances: (category, label, start, end). An event is found when an appearance of its kind overlaps it."""

    def matches(a: tuple[str, str, float, float], e: Event) -> bool:
        cat, label, start, end = a
        return cat == e.category and (not e.label or e.label == label) and start <= e.end + tolerance and end >= e.start - tolerance

    found = []
    for e in events:
        hits = [a for a in appearances if matches(a, e)]
        found.append({
            "event": f"{e.category}{'/' + e.label if e.label else ''} {e.start:.1f}–{e.end:.1f}s {e.note}".strip(),
            "found": bool(hits),
            "first_reported_at": round(min(h[2] for h in hits), 2) if hits else None,
        })
    result: dict[str, Any] = {"events": len(events), "found": sum(f["found"] for f in found), "tolerance_seconds": tolerance, "details": found}
    result["event_recall"] = _r(result["found"] / len(events)) if events else None
    if exhaustive:
        relevant = [a for a in appearances if a[0] in {e.category for e in events}]
        matched = sum(1 for a in relevant if any(matches(a, e) for e in events))
        result["appearance_precision"] = _r(matched / len(relevant)) if relevant else None
        result["unmatched_appearances"] = len(relevant) - matched
    return result
