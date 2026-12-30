"""Benchmark and evaluate the video pipeline on test footage, outside the evidence system.

Nothing here touches the database or evidence storage. Test videos and ground truth stay in their own
folder (default: VIDEO_DATASET_DIR, or ./video_testdata at the project root).

    # One video, measured speed and what was found:
    python -m app.video.benchmark run /data/public/people-detection.mp4

    # Every video in a folder, with a combined Markdown report:
    python -m app.video.benchmark run /data/public --md /data/reports/public.md

    # With ground truth (see app/video/evaluate.py for the formats):
    python -m app.video.benchmark run /data/MOT17/MOT17-04.mp4 --gt-mot /data/MOT17/train/MOT17-04-FRCNN/gt/gt.txt
    python -m app.video.benchmark run /data/mentors/cam1.mp4 --gt-events /data/mentors/cam1_events.csv --exhaustive

    # Number plates of moving vehicles, against an annotation CSV (plate,start_seconds,end_seconds[,condition]):
    python -m app.video.benchmark run /data/mentors/cam1.mp4 --recognition --gt-plates /data/mentors/cam1_plates.csv
    # ... and the same footage with the plate reading as it was before multi-frame fusion, for comparison:
    python -m app.video.benchmark run /data/mentors/cam1.mp4 --recognition --legacy-plates --gt-plates /data/mentors/cam1_plates.csv

    # Turn a MOTChallenge image sequence into a video (frame 1 of the sequence = frame 0 of the video):
    python -m app.video.benchmark mot-video /data/MOT17/train/MOT17-04-FRCNN /data/MOT17/MOT17-04.mp4
"""

import argparse
import configparser
import json
import os
import platform
import subprocess
import time
from collections import Counter
from pathlib import Path
from typing import Any

from app.core.config import get_settings
from app.video import evaluate, media

VIDEO_SUFFIXES = {".mp4", ".mov", ".avi", ".mkv"}


def _tracker(model: str, image_size: int, sample_fps: float, track_seconds: float, device: str):  # noqa: ANN202
    from app.video.detector import YoloByteTrack
    from app.video.models import ensure

    return YoloByteTrack(
        ensure(model), image_size=image_size, confidence=get_settings().video_confidence,
        track_frames=max(1, round(sample_fps * track_seconds)), device=device,
    )


class _ReadOnlyReader:
    """The plate reader without its separate detect step: makes the recogniser read plates the way it did
    before multi-frame fusion (the first samples, by size, every plate in them)."""

    def __init__(self, reader: Any) -> None:
        self._r = reader

    def read(self, image: Any) -> list:
        return self._r.read(image)

    def describe(self) -> dict:
        return self._r.describe() | {"mode": "legacy (no quality ranking, no frames between, whole-reading vote)"}


def _plate_recogniser(args: argparse.Namespace) -> tuple[Any, dict[str, Any]]:
    """A recogniser for plates only (no appearance fingerprints: not needed to measure plates)."""
    from app.video.recognition import PlateReader, Recogniser

    s = get_settings()
    reader = PlateReader(s.video_models_dir)
    if args.legacy_plates:
        return Recogniser(_ReadOnlyReader(reader), None, plate_samples=6), {"samples_per_track": 8, "plate_extra_frames": 0, "sample_max_side": 640}
    return (Recogniser(reader, None, plate_samples=s.video_plate_ocr_frames),
            {"samples_per_track": s.video_samples_per_track, "plate_extra_frames": s.video_plate_extra_frames, "sample_max_side": s.video_sample_max_side})


def run_one(path: Path, args: argparse.Namespace) -> dict[str, Any]:
    from app.video.pipeline import Settings, analyse

    hash_before = media.sha256_file(path)
    info = media.probe(path)
    tracker = _tracker(args.model, args.image_size, args.sample_fps, args.track_seconds, args.device)
    print(f"→ {path.name}: {info.get('duration_seconds') or 0:.1f}s, {info.get('width')}x{info.get('height')}, {info.get('fps')} fps", flush=True)
    recogniser, rec_settings = _plate_recogniser(args) if args.recognition else (None, {})

    def on_segment(seg: Any) -> None:
        samples = [(seconds, frame, crop) for _, seconds, frame, crop in seg.samples]
        seg.recognised = recogniser(samples, read_plates=True)

    t0 = time.monotonic()
    result = analyse(
        path, tracker, Settings(sample_fps=args.sample_fps, gap_seconds=args.gap_seconds, **rec_settings),
        fps_hint=info.get("fps"), frames_total=info.get("frame_count"), keep_boxes=bool(args.gt_mot),
        on_segment=on_segment if recogniser else None,
    )
    wall = time.monotonic() - t0
    report: dict[str, Any] = {
        "video": path.name,
        "metadata": info,
        "settings": {**tracker.describe(), "sample_fps": args.sample_fps, "gap_seconds": args.gap_seconds},
        "machine": {"platform": platform.platform(), "cpu_count": os.cpu_count()},
        "stats": result.stats,
        "wall_seconds": round(wall, 2),
        "realtime_factor": round((info.get("duration_seconds") or 0) / wall, 2) if wall else None,
        "appearances_by_label": dict(Counter(s.label for s in result.segments)),
        "original_unchanged": media.sha256_file(path) == hash_before,
        "appearances": [
            {"track_id": s.track_id, "label": s.label, "start": s.start.seconds, "end": s.end.seconds, "boxes": len(s.boxes),
             "max_confidence": round(max(b.confidence for b in s.boxes), 3)}
            for s in result.segments
        ],
    }
    if args.gt_mot:
        step = result.stats["sample_every_n_frames"]
        analysed = set(range(0, result.stats["frames_read"], step))
        gt = evaluate.read_mot(Path(args.gt_mot), args.min_visibility)
        preds = [(b.frame_number, b.label, b.confidence, b.box) for b in result.boxes]
        report["mot_person_detection"] = {**evaluate.mot_detection_metrics(preds, gt, analysed), "min_visibility": args.min_visibility,
                                          "ground_truth": str(args.gt_mot)}
    if recogniser:
        report["plates"] = plate_report(result.segments, Path(args.gt_plates) if args.gt_plates else None, args.legacy_plates)
        report["settings"]["plates"] = rec_settings | recogniser.plate_reader.describe()
    if args.gt_events:
        apps = [(s.category, s.label, s.start.seconds, s.end.seconds) for s in result.segments]
        report["event_metrics"] = {**evaluate.event_metrics(apps, evaluate.read_events(Path(args.gt_events)), args.tolerance, args.exhaustive),
                                   "ground_truth": str(args.gt_events)}
    return report


def _reading(seg: Any, legacy: bool) -> tuple[str | None, str, str | None, str | None]:
    """(text, status, evidence, masked) of one vehicle, as the chosen method reports it."""
    from app.video import plates
    from app.video.benchmark_moving import legacy_consensus

    r = seg.recognised
    if r is None or r.consensus is None:
        return None, "none", None, None
    if legacy:
        text, status = legacy_consensus([plates.Read(x[2].raw, x[2].ocr_confidence, x[2].detector_confidence) for x in r.plate_reads])
        return text, status, None, None
    c = r.consensus
    return c.text, c.status, c.evidence, c.fusion.masked if c.fusion else None


def plate_report(segments: list, gt_path: Path | None, legacy: bool) -> dict[str, Any]:
    """What was read on every vehicle; with an annotation file, accuracy per annotated vehicle and false matches.

    Annotation CSV: plate,start_seconds,end_seconds[,condition]. A vehicle counts as found when a vehicle
    appearance overlapping that time (±1 s) gives the match; any other appearance matching that registration
    is a false match. A reading claimed as 'read' that differs from the plate is a wrong reading.
    """
    import csv

    from app.services.video_targets import match_label
    from app.video import plates

    vehicles = [s for s in segments if s.category == "vehicle"]
    readings = {id(s): _reading(s, legacy) for s in vehicles}
    out: dict[str, Any] = {
        "method": "legacy" if legacy else "multi-frame fusion",
        "vehicle_appearances": len(vehicles),
        "with_a_plate_found": sum(1 for s in vehicles if s.recognised and s.recognised.plate_reads),
        "with_a_reading": sum(1 for s in vehicles if readings[id(s)][0]),
        "status": dict(Counter(readings[id(s)][1] for s in vehicles)),
        "ocr_runs": sum(len(s.recognised.plate_reads) for s in vehicles if s.recognised),
        "recognition_seconds": round(sum(s.recognised.seconds for s in vehicles if s.recognised), 2),
    }
    if not legacy:
        out["evidence"] = dict(Counter(readings[id(s)][2] for s in vehicles))
    out["readings"] = [{"track_id": s.track_id, "start": s.start.seconds, "end": s.end.seconds, "text": readings[id(s)][0],
                        "status": readings[id(s)][1], "evidence": readings[id(s)][2]} for s in vehicles if readings[id(s)][0]]
    if not gt_path:
        return out

    def found(truth: str, seg: Any) -> str | None:
        text, status, evidence, masked = readings[id(seg)]
        m = plates.match(truth, text, uncertain=status == "uncertain") if text else None
        if not legacy and (m is None or m.kind != "exact") and masked and 0 < masked.count("?") <= 2:
            mm = plates.match(truth, masked, uncertain=True)
            if mm and mm.distance == 0:
                m = plates.PlateMatch("close", masked, 0.0, "")
        if m is None:
            return None
        return m.kind if legacy else match_label(m.kind, evidence, status)

    strong = ("exact",) if legacy else ("High-confidence candidate", "Possible match")
    with gt_path.open() as f:
        items = list(csv.DictReader(f))
    windows: dict[str, list[tuple[float, float]]] = {}
    for item in items:  # the same vehicle can pass the camera more than once
        windows.setdefault(plates.clean(item["plate"]), []).append((float(item["start_seconds"]), float(item["end_seconds"])))

    def overlaps(s: Any, a: float, b: float) -> bool:
        return s.start.seconds <= b + 1 and s.end.seconds >= a - 1

    rows = []
    for item in items:
        truth = plates.clean(item["plate"])
        start, end = float(item["start_seconds"]), float(item["end_seconds"])
        near = [s for s in vehicles if overlaps(s, start, end)]
        # A false match: a vehicle seen when this registration was NOT in view (in none of its passes).
        elsewhere = [s for s in vehicles if not any(overlaps(s, a, b) for a, b in windows[truth])]
        results = [found(truth, s) for s in near]
        best = next((k for k in (*strong, "close", "Uncertain reading", "partial") if k in results), None)
        rows.append({
            "plate": truth, "condition": item.get("condition") or "", "start": start, "end": end,
            "vehicle_appearances_in_time": len(near),
            "plate_found": any(s.recognised and s.recognised.plate_reads for s in near),
            "read_exactly": any(readings[id(s)][0] == truth and readings[id(s)][1] == "read" for s in near),
            "single_frames_read_exactly": sum(1 for s in near if s.recognised for x in s.recognised.plate_reads if x[3] and x[3].text == truth),
            "frames_with_plate_ocr": sum(len(s.recognised.plate_reads) for s in near if s.recognised),
            "search_result": best,
            "false_matches": sum(1 for s in elsewhere if found(truth, s) in strong),
            "false_matches_any": sum(1 for s in elsewhere if found(truth, s)),
            "wrong_readings": [readings[id(s)][0] for s in near if readings[id(s)][1] == "read" and readings[id(s)][0] != truth],
        })
    n = len(rows) or 1
    by: dict[str, list] = {}
    for r in rows:
        by.setdefault(r["condition"] or "all", []).append(r)
    out["ground_truth"] = str(gt_path)
    out["annotated_vehicles"] = len(rows)
    out["plate_detection_recall"] = round(sum(r["plate_found"] for r in rows) / n, 4)
    out["exact_registration_accuracy"] = round(sum(r["read_exactly"] for r in rows) / n, 4)
    out["found_by_search_strong"] = sum(1 for r in rows if r["search_result"] in strong)
    out["found_by_search_any"] = sum(1 for r in rows if r["search_result"])
    out["false_matches_strong"] = sum(r["false_matches"] for r in rows)
    out["false_matches_any"] = sum(r["false_matches_any"] for r in rows)
    out["wrong_readings_claimed_read"] = sum(len(r["wrong_readings"]) for r in rows)
    out["single_frame_exact_rate"] = round(sum(r["single_frames_read_exactly"] for r in rows) / max(1, sum(r["frames_with_plate_ocr"] for r in rows)), 4)
    out["by_condition"] = {k: {"vehicles": len(v), "read_exactly": sum(r["read_exactly"] for r in v),
                               "found_by_search_strong": sum(1 for r in v if r["search_result"] in strong)} for k, v in by.items()}
    out["vehicles"] = rows
    return out


def _fmt(v: Any) -> str:
    return "—" if v is None else f"{v:.1%}" if isinstance(v, float) and 0 <= v <= 1 and not isinstance(v, bool) else str(v)


def markdown(reports: list[dict[str, Any]]) -> str:
    lines = [
        "# KATHAN AI Video Intelligence — benchmark report", "",
        f"Machine: {reports[0]['machine']['platform']}, {reports[0]['machine']['cpu_count']} CPUs visible. "
        f"Model: {reports[0]['settings']['weights']} on {reports[0]['settings']['device']}, image size {reports[0]['settings']['image_size']}, "
        f"{reports[0]['settings']['sample_fps']} analysed frames per second of video.", "",
        "| Video | Duration | Resolution | FPS | Total frames | Frames analysed | Processing time | Analysed FPS | Speed vs real time | Tracking IDs | Appearances | Peak memory |",
        "|---|---|---|---|---|---|---|---|---|---|---|---|",
    ]
    for r in reports:
        m, s = r["metadata"], r["stats"]
        lines.append(
            f"| {r['video']} | {m.get('duration_seconds') or 0:.1f} s | {m.get('width')}×{m.get('height')} | {m.get('fps') and round(m['fps'], 2)} | "
            f"{s['frames_read']} | {s['frames_analysed']} | {s['processing_seconds']:.1f} s | {s['frames_analysed_per_second']} | "
            f"{r['realtime_factor']}× | {s['tracking_ids']} | {s['appearances']} ({', '.join(f'{k} {v}' for k, v in sorted(r['appearances_by_label'].items()))}) | {s['peak_memory_mb']} MB |"
        )
    for r in reports:
        if "mot_person_detection" in r:
            d = r["mot_person_detection"]
            lines += ["", f"**{r['video']} — person detection vs MOT ground truth** (IoU ≥ {d['iou_threshold']}, visibility ≥ {d['min_visibility']}, "
                      f"{d['frames_evaluated']} analysed frames): precision {_fmt(d['precision'])}, recall {_fmt(d['recall'])}, F1 {_fmt(d['f1'])} "
                      f"({d['true_positives']} correct, {d['false_positives']} false positives, {d['missed']} missed)."]
        if "event_metrics" in r:
            e = r["event_metrics"]
            lines += ["", f"**{r['video']} — annotated events**: {e['found']} of {e['events']} found (recall {_fmt(e['event_recall'])})"
                      + (f", appearance precision {_fmt(e.get('appearance_precision'))}" if "appearance_precision" in e else "") + "."]
        if "plates" in r:
            pl = r["plates"]
            lines += ["", f"**{r['video']} — number plates ({pl['method']})**: {pl['vehicle_appearances']} vehicle appearances, "
                      f"plate found on {pl['with_a_plate_found']}, a registration reading on {pl['with_a_reading']} "
                      f"(status {pl['status']}{', evidence ' + str(pl['evidence']) if 'evidence' in pl else ''}); "
                      f"{pl['ocr_runs']} OCR runs, {pl['recognition_seconds']} s of recognition."]
            if "annotated_vehicles" in pl:
                lines += [f"Annotated vehicles {pl['annotated_vehicles']}: plate detection recall {_fmt(pl['plate_detection_recall'])}, "
                          f"exact registration {_fmt(pl['exact_registration_accuracy'])}, found by search (strong) {pl['found_by_search_strong']}, "
                          f"(any label) {pl['found_by_search_any']}, false matches (strong) {pl['false_matches_strong']}, (any) {pl['false_matches_any']}, "
                          f"wrong readings claimed as read {pl['wrong_readings_claimed_read']}, single-frame exact rate {_fmt(pl['single_frame_exact_rate'])}. "
                          f"By condition: {pl['by_condition']}"]
    lines += ["", "No figure in this report is estimated: every number was measured on this run. Accuracy is only reported where "
              "human-annotated ground truth was supplied."]
    return "\n".join(lines) + "\n"


def mot_video(seq_dir: Path, out: Path) -> None:
    ini = configparser.ConfigParser()
    ini.read(seq_dir / "seqinfo.ini")
    rate = ini.get("Sequence", "frameRate", fallback="30")
    ext = ini.get("Sequence", "imExt", fallback=".jpg")
    out.parent.mkdir(parents=True, exist_ok=True)
    subprocess.run(
        ["ffmpeg", "-nostdin", "-v", "error", "-y", "-framerate", rate, "-start_number", "1", "-i", str(seq_dir / "img1" / f"%06d{ext}"),
         "-c:v", "libx264", "-preset", "medium", "-crf", "17", "-pix_fmt", "yuv420p", str(out)],
        check=True,
    )
    print(f"Wrote {out} at {rate} fps")


def main() -> None:
    s = get_settings()
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = p.add_subparsers(dest="cmd", required=True)
    r = sub.add_parser("run")
    r.add_argument("path", type=Path, help="a video file, or a folder of videos")
    r.add_argument("--model", default=s.video_model)
    r.add_argument("--image-size", type=int, default=s.video_image_size)
    r.add_argument("--sample-fps", type=float, default=s.video_sample_fps)
    r.add_argument("--track-seconds", type=float, default=s.video_track_seconds)
    r.add_argument("--gap-seconds", type=float, default=s.video_gap_seconds)
    r.add_argument("--device", default=s.video_device)
    r.add_argument("--gt-mot", help="MOTChallenge gt.txt for this video")
    r.add_argument("--min-visibility", type=float, default=0.25)
    r.add_argument("--gt-events", help="event list CSV for this video")
    r.add_argument("--tolerance", type=float, default=1.0)
    r.add_argument("--exhaustive", action="store_true", help="the event list contains every person/vehicle appearance")
    r.add_argument("--recognition", action="store_true", help="also read number plates of vehicles")
    r.add_argument("--legacy-plates", action="store_true", help="read plates the way KATHAN did before multi-frame fusion")
    r.add_argument("--gt-plates", help="plate annotation CSV for this video: plate,start_seconds,end_seconds[,condition]")
    r.add_argument("--json", type=Path, help="write the full report as JSON")
    r.add_argument("--md", type=Path, help="write a Markdown summary")
    m = sub.add_parser("mot-video")
    m.add_argument("sequence", type=Path)
    m.add_argument("out", type=Path)
    args = p.parse_args()

    if args.cmd == "mot-video":
        mot_video(args.sequence, args.out)
        return
    videos = sorted(f for f in args.path.iterdir() if f.suffix.lower() in VIDEO_SUFFIXES) if args.path.is_dir() else [args.path]
    if not videos:
        raise SystemExit(f"No videos in {args.path}")
    reports = [run_one(v, args) for v in videos]
    text = markdown(reports)
    print(text)
    if args.json:
        args.json.parent.mkdir(parents=True, exist_ok=True)
        args.json.write_text(json.dumps(reports, indent=2, default=str))
    if args.md:
        args.md.parent.mkdir(parents=True, exist_ok=True)
        args.md.write_text(text)


if __name__ == "__main__":
    main()
