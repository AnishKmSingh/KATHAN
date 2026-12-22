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


def run_one(path: Path, args: argparse.Namespace) -> dict[str, Any]:
    from app.video.pipeline import Settings, analyse

    hash_before = media.sha256_file(path)
    info = media.probe(path)
    tracker = _tracker(args.model, args.image_size, args.sample_fps, args.track_seconds, args.device)
    print(f"→ {path.name}: {info.get('duration_seconds') or 0:.1f}s, {info.get('width')}x{info.get('height')}, {info.get('fps')} fps", flush=True)
    t0 = time.monotonic()
    result = analyse(
        path, tracker, Settings(sample_fps=args.sample_fps, gap_seconds=args.gap_seconds),
        fps_hint=info.get("fps"), frames_total=info.get("frame_count"), keep_boxes=bool(args.gt_mot),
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
    if args.gt_events:
        apps = [(s.category, s.label, s.start.seconds, s.end.seconds) for s in result.segments]
        report["event_metrics"] = {**evaluate.event_metrics(apps, evaluate.read_events(Path(args.gt_events)), args.tolerance, args.exhaustive),
                                   "ground_truth": str(args.gt_events)}
    return report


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
