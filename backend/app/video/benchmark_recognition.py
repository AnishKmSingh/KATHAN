"""Measure stage 2 recognition on real, human-labelled data. Touches no database and no evidence.

    # Number plates in whole photographs (Pascal VOC XML with the plate text as an attribute):
    python -m app.video.benchmark_recognition plates-voc /data/indian_plates_dcl --md /data/reports/plates_voc.md

    # The OCR alone, on plate crops (a folder with labels.csv: filename,text):
    python -m app.video.benchmark_recognition plates-crops /data/indian_plates_hf/crops --md /data/reports/plates_crops.md

    # Re-finding a vehicle in CCTV from one of its appearances (VIRAT ground-truth tracks):
    python -m app.video.benchmark_recognition target-virat /data/virat/VIRAT_S_040000_09_001194_001574.mp4 \
        /data/virat/annotations/VIRAT_S_040000_09_001194_001574.objects.txt --md /data/reports/target_040000_09.md

Every figure is computed from these runs against the labels. Model confidence is never reported as accuracy.
"""

import argparse
import csv
import json
import time
import xml.etree.ElementTree as ET
from collections import Counter, defaultdict
from pathlib import Path
from typing import Any

import numpy as np

from app.core.config import get_settings
from app.video import plates
from app.video.evaluate import iou


def _reader():  # noqa: ANN202
    from app.video.recognition import PlateReader

    return PlateReader(get_settings().video_models_dir)


def _char_accuracy(truth: str, read: str) -> float:
    """1 - edit distance / length of the truth (plain edit distance, every character costs 1)."""
    prev = list(range(len(read) + 1))
    for i, a in enumerate(truth, 1):
        cur = [i]
        for j, b in enumerate(read, 1):
            cur.append(min(prev[j] + 1, cur[j - 1] + 1, prev[j - 1] + (a != b)))
        prev = cur
    return max(0.0, 1 - prev[-1] / max(1, len(truth)))


def _summary(rows: list[dict[str, Any]]) -> dict[str, Any]:
    """rows: {truth, text (formatted reading or None), raw, status}."""
    n = len(rows)
    exact = sum(1 for r in rows if r["text"] == r["truth"])
    formatted = [r for r in rows if r["text"]]
    wrong_formatted = [r for r in formatted if r["text"] != r["truth"]]
    by_status: dict[str, Counter] = defaultdict(Counter)
    for r in rows:
        by_status[r["status"]]["total"] += 1
        by_status[r["status"]]["exact"] += r["text"] == r["truth"]
    near = sum(1 for r in rows if r["text"] and r["text"] != r["truth"] and plates.match(r["truth"], r["text"]) is not None)
    return {
        "plates": n,
        "exact_match": exact,
        "exact_match_accuracy": round(exact / n, 4) if n else None,
        "formatted_readings": len(formatted),
        "formatted_but_wrong": len(wrong_formatted),
        # Of the readings KATHAN would show as a registration number, how many were right.
        "precision_of_formatted_readings": round((len(formatted) - len(wrong_formatted)) / len(formatted), 4) if formatted else None,
        "wrong_but_found_as_close_match": near,
        "no_formatted_reading": n - len(formatted),
        "mean_character_accuracy": round(sum(_char_accuracy(r["truth"], plates.clean(r["text"] or r["raw"])) for r in rows) / n, 4) if n else None,
        "by_status": {k: dict(v) for k, v in by_status.items()},
        "errors": [{"truth": r["truth"], "read": r["text"], "raw": r["raw"]} for r in rows if r["text"] != r["truth"]][:40],
    }


# ---- number plates in photographs -----------------------------------------------------------


def plates_voc(folder: Path) -> dict[str, Any]:
    import cv2

    reader = _reader()
    rows, timings, false_plates = [], [], 0
    images = 0
    for xml in sorted((folder / "Annotations").glob("*.xml")):
        root = ET.parse(xml).getroot()
        truths = []
        for obj in root.iter("object"):
            text = next((a.findtext("value") for a in obj.iter("attribute") if a.findtext("name") != "rotation"), None)
            bb = obj.find("bndbox")
            box = tuple(float(bb.findtext(k)) for k in ("xmin", "ymin", "xmax", "ymax"))
            truths.append((plates.clean(text) if text else None, box))
        if not any(t for t, _ in truths):
            continue  # only images whose plates were transcribed by the annotators
        image = cv2.imread(str(folder / "images" / root.findtext("filename")))
        if image is None:
            continue
        images += 1
        t0 = time.perf_counter()
        reads = reader.read(image)
        timings.append(time.perf_counter() - t0)
        used = set()
        for truth, box in truths:
            best = max(range(len(reads)), key=lambda i: iou(reads[i].box, box), default=None)
            matched = best is not None and iou(reads[best].box, box) >= 0.3 and best not in used
            if matched:
                used.add(best)
            if truth is None:
                continue
            r = reads[best] if matched else None
            c = plates.consensus([plates.Read(r.raw, r.ocr_confidence, r.detector_confidence)]) if r else None
            rows.append({"truth": truth, "text": c.text if c else None, "raw": r.raw if r else "", "status": c.status if c else "not_detected",
                         "detected": matched})
        false_plates += len(reads) - len(used)
    out = _summary(rows)
    out |= {"dataset": str(folder), "images": images, "plates_detected": sum(r["detected"] for r in rows),
            "plate_detection_recall": round(sum(r["detected"] for r in rows) / len(rows), 4) if rows else None,
            "detections_without_a_labelled_plate": false_plates,
            "seconds_per_image": round(sum(timings) / len(timings), 3) if timings else None, "reader": reader.describe()}
    return out


def plates_crops(folder: Path) -> dict[str, Any]:
    import cv2

    reader = _reader()
    rows, timings = [], []
    with (folder / "labels.csv").open() as f:
        for index, item in enumerate(csv.DictReader(f)):
            image = cv2.imread(str(folder / item["filename"]))
            if image is None:
                continue
            t0 = time.perf_counter()
            raw, score = reader.read_crop(image)
            timings.append(time.perf_counter() - t0)
            c = plates.consensus([plates.Read(raw, score, 1.0)])
            # The OCR pre-processing was chosen on every 5th crop of the first 1500 (300 crops); the rest is held out.
            rows.append({"truth": plates.clean(item["text"]), "text": c.text, "raw": raw, "status": c.status, "tuning": index % 5 == 0 and index < 1500})
    out = _summary(rows)
    out["tuning_subset"] = {k: v for k, v in _summary([r for r in rows if r["tuning"]]).items() if k not in ("errors", "by_status")}
    out["held_out"] = {k: v for k, v in _summary([r for r in rows if not r["tuning"]]).items() if k not in ("errors", "by_status")}
    out |= {"dataset": str(folder), "seconds_per_plate": round(sum(timings) / len(timings), 4) if timings else None, "reader": reader.describe()}
    return out


# ---- finding a vehicle again in CCTV ------------------------------------------------------------


def read_virat(path: Path) -> dict[int, list[tuple[int, int, tuple[float, float, float, float]]]]:
    """VIRAT objects.txt -> frame -> [(object id, type, box)]. Types: 1 person, 2 car, 3 other vehicle, 4 object, 5 bike."""
    by_frame: dict[int, list] = defaultdict(list)
    for line in path.read_text().splitlines():
        p = line.split()
        if len(p) < 8:
            continue
        oid, frame, x, y, w, h, kind = int(p[0]), int(p[2]), float(p[3]), float(p[4]), float(p[5]), float(p[6]), int(p[7])
        by_frame[frame].append((oid, kind, (x, y, x + w, y + h)))
    return by_frame


def target_virat(video: Path, objects: Path, sample_fps: float, samples: int) -> dict[str, Any]:
    from app.video.benchmark import _tracker
    from app.video.pipeline import Settings, analyse
    from app.video.recognition import DinoEmbedder, Recogniser

    s = get_settings()
    reader = _reader()
    embedder = DinoEmbedder(s.video_models_dir)
    recogniser = Recogniser(reader, embedder)

    def on_segment(seg: Any) -> None:
        if seg.samples:
            seg.recognised = recogniser([(sec, fr, crop) for _, sec, fr, crop in seg.samples], read_plates=True)

    tracker = _tracker(s.video_model, s.video_image_size, sample_fps, s.video_track_seconds, s.video_device)
    t0 = time.monotonic()
    result = analyse(video, tracker, Settings(sample_fps=sample_fps, gap_seconds=s.video_gap_seconds, samples_per_track=samples),
                     on_segment=on_segment)
    wall = time.monotonic() - t0

    gt = read_virat(objects)
    vehicles = [seg for seg in result.segments if seg.category == "vehicle" and seg.recognised is not None and seg.recognised.embeddings]
    # Which labelled vehicle each appearance is: the ground-truth object its boxes overlap (IoU >= 0.5) most often.
    identity: dict[int, int | None] = {}
    for i, seg in enumerate(vehicles):
        votes: Counter = Counter()
        for b in seg.boxes:
            cands = [(iou(b.box, box), oid) for oid, kind, box in gt.get(b.frame_number, []) if kind in (2, 3)]
            if cands:
                best = max(cands)
                if best[0] >= 0.5:
                    votes[best[1]] += 1
        top = votes.most_common(1)
        identity[i] = top[0][0] if top and top[0][1] >= 0.5 * len(seg.boxes) else None

    vecs = [np.stack([v for _, _, v in seg.recognised.embeddings]) for seg in vehicles]
    queries = [i for i in identity if identity[i] is not None and sum(1 for j in identity if j != i and identity[j] == identity[i])]

    def ranked(i: int) -> list[tuple[float, int]]:
        q = vecs[i][0]  # the appearance's best crop, as a single reference picture would be
        return sorted(((float((vecs[j] @ q).max()), j) for j in range(len(vehicles)) if j != i), reverse=True)

    top1 = r5 = r10 = 0
    aps, same, diff = [], [], []
    hard_q = hard_top10 = 0
    for i in queries:
        order = ranked(i)
        rel = [identity[j] == identity[i] for _, j in order]
        top1 += rel[0]
        r5 += any(rel[:5])
        r10 += any(rel[:10])
        hits, precisions = 0, []
        for k, r in enumerate(rel, 1):
            if r:
                hits += 1
                precisions.append(hits / k)
        aps.append(sum(precisions) / hits)
        for sim, j in order:
            (same if identity[j] == identity[i] else diff).append(sim)
        # Harder: the other appearances of the same vehicle that start 30 s or more away from the query.
        far = [j for _, j in order if identity[j] == identity[i] and abs(vehicles[j].start.seconds - vehicles[i].start.seconds) >= 30]
        if far:
            hard_q += 1
            hard_top10 += any(j in far for _, j in order[:10])

    def above(values: list[float], t: float) -> int:
        return sum(1 for v in values if v >= t)

    thresholds = {}
    for t in (0.5, 0.55, 0.6, 0.65, 0.7, 0.75, 0.8, 0.85):
        tp, fp = above(same, t), above(diff, t)
        thresholds[str(t)] = {"pairs_same_vehicle_above": tp, "pairs_different_vehicle_above": fp,
                              "precision": round(tp / (tp + fp), 4) if tp + fp else None, "recall_of_same_pairs": round(tp / len(same), 4) if same else None}
    consensus = [seg.recognised.consensus for seg in vehicles if seg.recognised.consensus]
    n = len(queries)
    return {
        "video": video.name, "ground_truth": objects.name, "sample_fps": sample_fps, "samples_per_track": samples,
        "processing_seconds": round(wall, 1), "recognition_seconds": result.stats.get("recognition_seconds"),
        "duration_seconds": result.stats["frames_read"] / (result.stats["source_fps"] or 30),
        "vehicle_appearances": len(vehicles), "matched_to_ground_truth": sum(1 for v in identity.values() if v is not None),
        "labelled_vehicles_seen": len({v for v in identity.values() if v is not None}),
        "labelled_vehicles_with_several_appearances": len({identity[i] for i in queries}),
        "queries": n,
        "top1_accuracy": round(top1 / n, 4) if n else None,
        "recall_at_5": round(r5 / n, 4) if n else None,
        "recall_at_10": round(r10 / n, 4) if n else None,
        "mean_average_precision": round(sum(aps) / n, 4) if n else None,
        "hard_queries_30s_apart": hard_q, "hard_recall_at_10": round(hard_top10 / hard_q, 4) if hard_q else None,
        "similarity_same_vehicle_median": round(float(np.median(same)), 4) if same else None,
        "similarity_different_vehicle_median": round(float(np.median(diff)), 4) if diff else None,
        "similarity_different_vehicle_p99": round(float(np.percentile(diff, 99)), 4) if diff else None,
        "thresholds": thresholds,
        "plates_found_on_vehicles": sum(1 for c in consensus if c.reads),
        "plates_read": sum(1 for c in consensus if c.text),
        "plate_texts": [c.text for c in consensus if c.text],
    }


# ---- reports ---------------------------------------------------------------------------------------


def _pct(v: Any) -> str:
    return "—" if v is None else f"{v:.1%}"


def md_plates(title: str, r: dict[str, Any]) -> str:
    lines = [f"## {title}", "", f"Dataset: `{r['dataset']}`. Reader: {r['reader'].get('plate_detector', '')} + {r['reader'].get('ocr')}.", "",
             "| Measure | Value |", "|---|---|", f"| Labelled plates | {r['plates']} |"]
    if "plate_detection_recall" in r:
        lines += [f"| Plates found by the plate detector (IoU ≥ 0.3) | {r['plates_detected']} ({_pct(r['plate_detection_recall'])}) |",
                  f"| Detections where no plate was labelled | {r['detections_without_a_labelled_plate']} |"]
    lines += [
        f"| **Exact match (every character right)** | **{r['exact_match']} ({_pct(r['exact_match_accuracy'])})** |",
        f"| Read as a valid Indian registration | {r['formatted_readings']} |",
        f"| … of which wrong | {r['formatted_but_wrong']} (precision {_pct(r['precision_of_formatted_readings'])}) |",
        f"| … wrong, but within a close match of the truth | {r['wrong_but_found_as_close_match']} |",
        f"| No valid reading (shown as partial / not legible) | {r['no_formatted_reading']} |",
        f"| Mean character accuracy | {_pct(r['mean_character_accuracy'])} |",
    ]
    t = r.get("seconds_per_image") or r.get("seconds_per_plate")
    if t:
        lines.append(f"| Time per {'image' if 'seconds_per_image' in r else 'plate'} (CPU) | {t * 1000:.0f} ms |")
    for part, label in (("tuning_subset", "used to choose the OCR pre-processing"), ("held_out", "not used for any choice")):
        if part in r:
            x = r[part]
            lines.append(f"| Exact match, {x['plates']} crops {label} | {x['exact_match']} ({_pct(x['exact_match_accuracy'])}); "
                         f"precision of valid readings {_pct(x['precision_of_formatted_readings'])} |")
    lines += ["", "By reading status: " + ", ".join(f"{k}: {v.get('exact', 0)}/{v['total']} exact" for k, v in sorted(r["by_status"].items())), ""]
    return "\n".join(lines)


def md_target(rows: list[dict[str, Any]]) -> str:
    lines = ["## Re-finding a vehicle from one of its appearances (VIRAT ground truth)", "",
             "Each vehicle appearance whose labelled vehicle appears more than once is used as the reference picture; all other vehicle appearances "
             "of the video are ranked by appearance similarity. Relevant = the same labelled VIRAT vehicle.", "",
             "| Video | Vehicle appearances | Labelled vehicles | Queries | Top-1 | Recall@5 | Recall@10 | mAP | Recall@10, ≥30 s apart | Median sim. same / different | Plates read |",
             "|---|---|---|---|---|---|---|---|---|---|---|"]
    for r in rows:
        lines.append(f"| {r['video']} | {r['vehicle_appearances']} | {r['labelled_vehicles_seen']} | {r['queries']} | {_pct(r['top1_accuracy'])} | {_pct(r['recall_at_5'])} | "
                     f"{_pct(r['recall_at_10'])} | {_pct(r['mean_average_precision'])} | {_pct(r['hard_recall_at_10'])} ({r['hard_queries_30s_apart']} q.) | "
                     f"{r['similarity_same_vehicle_median']} / {r['similarity_different_vehicle_median']} | {r['plates_read']} of {r['vehicle_appearances']} |")
    lines += ["", "Precision of a similarity threshold (pairs of appearances, all videos together):", "",
              "| Similarity ≥ | Same-vehicle pairs | Different-vehicle pairs | Precision | Recall of same-vehicle pairs |", "|---|---|---|---|---|"]
    for t in rows[0]["thresholds"]:
        tp = sum(r["thresholds"][t]["pairs_same_vehicle_above"] for r in rows)
        fp = sum(r["thresholds"][t]["pairs_different_vehicle_above"] for r in rows)
        total_same = sum(r["thresholds"][t]["pairs_same_vehicle_above"] / r["thresholds"][t]["recall_of_same_pairs"] for r in rows if r["thresholds"][t]["recall_of_same_pairs"])
        lines.append(f"| {t} | {tp} | {fp} | {_pct(tp / (tp + fp) if tp + fp else None)} | {_pct(tp / total_same if total_same else None)} |")
    return "\n".join(lines) + "\n"


def main() -> None:
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = p.add_subparsers(dest="cmd", required=True)
    for name in ("plates-voc", "plates-crops"):
        c = sub.add_parser(name)
        c.add_argument("folder", type=Path)
        c.add_argument("--json", type=Path)
        c.add_argument("--md", type=Path)
    t = sub.add_parser("target-virat")
    t.add_argument("pairs", nargs="+", type=Path, help="video objects.txt [video objects.txt ...]")
    t.add_argument("--sample-fps", type=float, default=get_settings().video_sample_fps)
    t.add_argument("--samples", type=int, default=get_settings().video_samples_per_track)
    t.add_argument("--json", type=Path)
    t.add_argument("--md", type=Path)
    args = p.parse_args()

    if args.cmd == "plates-voc":
        result: Any = plates_voc(args.folder)
        text = md_plates("Number plates in whole photographs", result)
    elif args.cmd == "plates-crops":
        result = plates_crops(args.folder)
        text = md_plates("Plate OCR on plate crops", result)
    else:
        if len(args.pairs) % 2:
            raise SystemExit("Give video and objects.txt in pairs.")
        result = [target_virat(v, o, args.sample_fps, args.samples) for v, o in zip(args.pairs[::2], args.pairs[1::2], strict=True)]
        text = md_target(result)
    print(text)
    for path, content in ((args.json, json.dumps(result, indent=2, default=str)), (args.md, text)):
        if path:
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text(content)


if __name__ == "__main__":
    main()
