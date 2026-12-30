"""Measure number-plate reading on MOVING vehicles: single frame vs. the previous method vs. multi-frame fusion.

Touches no database and no evidence. Two kinds of test:

1. `sequences` / `photos`: CONTROLLED SIMULATION on real Indian plates. No public CCTV video with
   readable Indian plates was found, so each real plate (a labelled crop, or a labelled photograph of a
   vehicle) is turned into a 10-frame "pass" past a camera: shrunk to CCTV plate sizes, moved by a
   fraction of a pixel per frame, blurred along the direction of motion in proportion to speed, given
   sensor noise and JPEG compression, and, per condition, darkened (night), turned (perspective),
   partly covered (another vehicle) or cut off at the image edge. This isolates the effect of the
   reading method on the same frames. It is NOT real CCTV and the figures are not CCTV accuracy.

       python -m app.video.benchmark_moving sequences /data/indian_plates_hf/crops --plates 120 --md /data/reports/moving_sequences.md
       python -m app.video.benchmark_moving photos /data/indian_plates_dcl --md /data/reports/moving_photos.md

2. `video`: REAL footage with an annotation file (CSV: plate,start_seconds,end_seconds[,condition]) giving,
   for each vehicle whose plate a person can read, its registration and when it is in view. Runs the
   real pipeline (YOLO26 + ByteTrack + recognition) on the file and reports, per annotated vehicle,
   whether KATHAN read it, how, and how many false matches it produced. Use it on the mentors' footage.

       python -m app.video.benchmark_moving video /data/mentors/cam1.mp4 /data/mentors/cam1_plates.csv --md /data/reports/cam1_plates.md

Every figure is computed against the labels. OCR or detector scores are never reported as accuracy.
"""

import argparse
import csv
import json
import random
import time
import xml.etree.ElementTree as ET
from collections import defaultdict
from collections.abc import Callable
from concurrent.futures import ProcessPoolExecutor
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import numpy as np

from app.video import plates

FRAMES = 10  # a 2-second pass at 5 analysed frames per second
OCR_BUDGET = 6  # OCR runs per vehicle, the same for the previous and the new method

# Condition -> how the pass looks. Sizes are plate heights in pixels; blur is the length of the motion
# smear in pixels at that size (a plate 20 px high moving 8 px during the exposure is "fast").
CONDITIONS: dict[str, dict[str, Any]] = {
    "stationary": {"height": (22, 22), "blur": (0, 0), "noise": 3},
    "slow": {"height": (18, 26), "blur": (1, 3), "noise": 3},
    "fast": {"height": (16, 28), "blur": (5, 9), "noise": 4},
    "turning": {"height": (18, 26), "blur": (2, 4), "noise": 3, "yaw": (0, 40)},
    "night": {"height": (18, 26), "blur": (2, 5), "noise": 9, "dark": True},
    "low_resolution": {"height": (11, 15), "blur": (1, 3), "noise": 3},
    "partly_hidden": {"height": (18, 26), "blur": (1, 3), "noise": 3, "occlude": 0.5},
    "plate_cut_off": {"height": (18, 26), "blur": (1, 3), "noise": 3, "cut": 0.3},
}


# ---- degradation -----------------------------------------------------------------------------


def degrade(image: np.ndarray, plate_h: float, img_plate_h: float, blur: float, noise: float, rng: random.Random, *,
            yaw: float = 0.0, dark: bool = False, occlude: tuple[float, float] | None = None, cut: float = 0.0,
            plate_box: tuple[float, float, float, float] | None = None) -> np.ndarray:
    """One simulated CCTV frame of `image`, scaled so its plate is `plate_h` pixels high."""
    import cv2

    img = image.copy()
    h, w = img.shape[:2]
    box = plate_box or (0, 0, w, h)
    if occlude:  # another vehicle covers part of the plate (in original pixels)
        x1, y1, x2, y2 = box
        start, width = occlude
        cv2.rectangle(img, (int(x1 + (x2 - x1) * start), int(y1 - 2)), (int(x1 + (x2 - x1) * (start + width)), int(y2 + 2)), (70, 70, 70), -1)
    if yaw:  # the vehicle turns: one side of the plate further away (perspective)
        k = np.tan(np.radians(yaw)) * 0.35
        src = np.float32([[0, 0], [w, 0], [w, h], [0, h]])
        dst = np.float32([[0, 0], [w, h * k / 2], [w, h - h * k / 2], [0, h]])
        img = cv2.warpPerspective(img, cv2.getPerspectiveTransform(src, dst), (w, h), borderMode=cv2.BORDER_REPLICATE)
    # Sub-pixel position: real frames sample the plate at a slightly different place each time.
    dx, dy = rng.random(), rng.random()
    img = cv2.warpAffine(img, np.float32([[1, 0, dx], [0, 1, dy]]), (w, h), borderMode=cv2.BORDER_REPLICATE)
    scale = plate_h / img_plate_h
    img = cv2.resize(img, (max(8, round(w * scale)), max(8, round(h * scale))), interpolation=cv2.INTER_AREA)
    if blur >= 1:  # linear motion smear, mostly horizontal
        n = max(2, int(round(blur)))
        kernel = np.zeros((n, n), np.float32)
        kernel[n // 2, :] = 1.0
        angle = rng.uniform(-15, 15)
        kernel = cv2.warpAffine(kernel, cv2.getRotationMatrix2D((n / 2 - 0.5, n / 2 - 0.5), angle, 1.0), (n, n))
        img = cv2.filter2D(img, -1, kernel / max(kernel.sum(), 1e-6))
    img = img.astype(np.float32)
    if dark:
        img = 255.0 * (img / 255.0) ** 1.6 * 0.35
    img += np.random.default_rng(rng.randrange(1 << 30)).normal(0, noise, img.shape)
    img = np.clip(img, 0, 255).astype(np.uint8)
    if cut:  # the plate runs off the edge of the picture: those characters were never recorded
        sh, sw = img.shape[:2]
        x1, _, x2, _ = (v * scale for v in box)
        img = img[:, : max(4, int(x2 - (x2 - x1) * cut))] if rng.random() < 0.5 else img[:, int(x1 + (x2 - x1) * cut) :]
    ok, buf = cv2.imencode(".jpg", img, [cv2.IMWRITE_JPEG_QUALITY, 40])  # CCTV recorders compress hard
    return cv2.imdecode(buf, cv2.IMREAD_COLOR)


def make_pass(image: np.ndarray, img_plate_h: float, condition: str, seed: int,
              plate_box: tuple[float, float, float, float] | None = None) -> list[tuple[float, np.ndarray]]:
    """FRAMES frames of one vehicle passing, as (plate height, frame), in time order."""
    c = CONDITIONS[condition]
    rng = random.Random(seed)
    frames = []
    hidden = set(rng.sample(range(FRAMES), int(FRAMES * c.get("occlude", 0))))
    for i in range(FRAMES):
        t = i / (FRAMES - 1)
        ph = c["height"][0] + (c["height"][1] - c["height"][0]) * t
        blur = rng.uniform(*c["blur"]) if c["blur"][1] else 0.0
        yaw = c["yaw"][0] + (c["yaw"][1] - c["yaw"][0]) * t if "yaw" in c else 0.0
        occlude = (rng.uniform(0, 0.6), 0.35) if i in hidden else None
        frames.append((ph, degrade(image, ph, img_plate_h, blur, c["noise"], rng, yaw=yaw, dark=c.get("dark", False),
                                   occlude=occlude, cut=c.get("cut", 0.0), plate_box=plate_box)))
    return frames


# ---- the methods compared --------------------------------------------------------------------


def legacy_consensus(reads: list[plates.Read]) -> tuple[str | None, str]:
    """The reading rule before multi-frame fusion: whole readings voted, 'read' with 2 identical frames
    or one clean confident read."""
    weights: dict[str, float] = defaultdict(float)
    groups: dict[str, list[plates.Read]] = defaultdict(list)
    for r in reads:
        r.plate = r.plate or plates.parse(r.raw)
        if r.plate:
            weights[r.plate.text] += r.weight
            groups[r.plate.text].append(r)
    if not weights:
        return None, "none"
    text = sorted(weights, key=lambda t: (-weights[t], t))[0]
    best = groups[text]
    conf = sum(r.ocr_confidence for r in best) / len(best)
    corrections = min(r.plate.corrections for r in best)
    return text, "read" if len(best) >= 2 or (corrections == 0 and conf >= 0.9) else "uncertain"


@dataclass
class FrameRead:
    index: int
    plate_h: float
    found: bool  # the plate detector found a plate in this frame
    read: plates.Read | None  # OCR of the frame's best plate
    quality: float
    seconds: float


def _ocr_frames(reader: Any, frames: list[tuple[float, np.ndarray]], detect: bool) -> list[FrameRead]:
    """Detect (optionally) and OCR every frame once; each method then picks from these."""
    from app.video.recognition import PlateCandidate, plate_measures

    out = []
    for i, (ph, img) in enumerate(frames):
        t0 = time.perf_counter()
        if detect:
            cands = reader.detect(img)
            w = img.shape[1] or 1
            cand = max(cands, key=lambda c: c.quality * (1 - 0.6 * abs((c.box[0] + c.box[2]) / 2 / w - 0.5)), default=None)
        else:  # plate crops: the detector is bypassed, the crop is the plate
            s, c = plate_measures(img)
            cand = PlateCandidate(1.0, (0.0, 0.0, float(img.shape[1]), float(img.shape[0])), img, s, c)
        r = reader.ocr(cand) if cand is not None else None
        read = plates.Read(r.raw, r.ocr_confidence, r.detector_confidence, frame=i, cut=r.cut) if r else None
        out.append(FrameRead(i, ph, cand is not None, read, cand.quality if cand else 0.0, time.perf_counter() - t0))
    return out


def evaluate_methods(truth: str, frames: list[FrameRead]) -> dict[str, Any]:
    """What each method reports for one vehicle, from the same per-frame reads."""
    for f in frames:
        if f.read and f.read.plate is None:
            f.read.plate = plates.parse(f.read.raw)
    read_frames = [f for f in frames if f.read]
    # Single frame: every frame on its own (its own one-read consensus), averaged.
    single = [plates.consensus([plates.Read(f.read.raw, f.read.ocr_confidence, f.read.detector_confidence, f.read.plate, 0)])
              if f.read else None for f in frames]
    single_right = [bool(c and c.status == "read" and c.text == truth) for c in single]
    single_wrong = [bool(c and c.status == "read" and c.text != truth) for c in single]
    single_raw_right = [bool(f.read and f.read.plate and f.read.plate.text == truth) for f in frames]
    # Previous method: the 6 largest views (the old samples were the biggest boxes), whole readings voted.
    legacy_pick = sorted(read_frames, key=lambda f: -f.plate_h)[:OCR_BUDGET]
    l_text, l_status = legacy_consensus([plates.Read(f.read.raw, f.read.ocr_confidence, f.read.detector_confidence) for f in legacy_pick])
    # New method: best plates first (size, sharpness, contrast), at most 6 OCR, early stop, character fusion.
    ranked = sorted(read_frames, key=lambda f: -f.quality)[:OCR_BUDGET]
    reads, ocr_runs = [], 0
    for f in ranked:
        reads.append(plates.Read(f.read.raw, f.read.ocr_confidence, f.read.detector_confidence, f.read.plate, f.index, cut=f.read.cut))
        ocr_runs += 1
        texts = [r.plate.text for r in reads if r.plate]
        if len(texts) >= 3 and len(set(texts)) == 1 and all(r.plate.corrections == 0 for r in reads if r.plate):
            break
    c = plates.consensus(reads)
    return {
        "truth": truth,
        "frames_plate_found": sum(f.found for f in frames),
        "single_frame_right": sum(single_right) / len(frames),
        "single_frame_wrong": sum(single_wrong) / len(frames),
        "single_frame_ocr_right": sum(single_raw_right) / len(frames),
        "legacy": {"text": l_text, "status": l_status, "ocr_runs": len(legacy_pick)},
        "new": {"text": c.text, "status": c.status, "evidence": c.evidence, "masked": c.fusion.masked if c.fusion else None,
                "frames": c.fusion.frames if c.fusion else 0, "recovered": c.recovered, "ocr_runs": ocr_runs},
        "seconds_per_frame": sum(f.seconds for f in frames) / len(frames),
    }


def _match_label_new(truth: str, row: dict) -> str | None:
    from app.services.video_targets import match_label

    n = row["new"]
    m = plates.match(truth, n["text"], uncertain=n["status"] == "uncertain") if n["text"] else None
    if (m is None or m.kind != "exact") and n["masked"] and 0 < n["masked"].count("?") <= 2:
        mm = plates.match(truth, n["masked"], uncertain=True)
        if mm and mm.distance == 0:
            m = plates.PlateMatch("close", n["masked"], 0.0, "")
    return match_label(m.kind, n["evidence"], n["status"]) if m else None


def _legacy_found(truth: str, row: dict) -> str | None:
    lg = row["legacy"]
    m = plates.match(truth, lg["text"], uncertain=lg["status"] == "uncertain") if lg["text"] else None
    return m.kind if m else None


def summarise(rows: list[dict]) -> dict[str, Any]:
    """Accuracy and false matches per method. A false match: searching another vehicle's registration
    returns this vehicle (as 'exact' or 'close' for the previous method; as High-confidence or Possible for the new)."""
    n = len(rows)
    truths = [r["truth"] for r in rows]
    out: dict[str, Any] = {"vehicles": n}
    if not n:
        return out
    pct = lambda k: round(100 * k / n, 1)  # noqa: E731
    out["plate_found_in_at_least_one_frame_pct"] = pct(sum(r["frames_plate_found"] > 0 for r in rows))
    out["plate_detection_recall_per_frame_pct"] = round(100 * sum(r["frames_plate_found"] for r in rows) / (n * FRAMES), 1)
    out["single_frame_ocr_right_pct"] = round(100 * sum(r["single_frame_ocr_right"] for r in rows) / n, 1)
    out["single_frame_reported_right_pct"] = round(100 * sum(r["single_frame_right"] for r in rows) / n, 1)
    out["single_frame_reported_wrong_pct"] = round(100 * sum(r["single_frame_wrong"] for r in rows) / n, 1)
    lg_right = sum(r["legacy"]["status"] == "read" and r["legacy"]["text"] == r["truth"] for r in rows)
    lg_wrong = sum(r["legacy"]["status"] == "read" and r["legacy"]["text"] != r["truth"] for r in rows)
    nw_right = sum(r["new"]["status"] == "read" and r["new"]["text"] == r["truth"] for r in rows)
    nw_wrong = sum(r["new"]["status"] == "read" and r["new"]["text"] != r["truth"] for r in rows)
    out["previous_read_right_pct"], out["previous_read_wrong_pct"] = pct(lg_right), pct(lg_wrong)
    out["new_read_right_pct"], out["new_read_wrong_pct"] = pct(nw_right), pct(nw_wrong)
    out["new_by_evidence"] = {}
    for ev in ("high", "possible", "uncertain", "insufficient"):
        group = [r for r in rows if r["new"]["evidence"] == ev]
        out["new_by_evidence"][ev] = {"vehicles": len(group), "text_right": sum(r["new"]["text"] == r["truth"] for r in group)}
    out["new_recovered_from_characters"] = sum(r["new"]["recovered"] for r in rows)
    out["new_recovered_right"] = sum(r["new"]["recovered"] and r["new"]["text"] == r["truth"] for r in rows)
    # Searching for each vehicle's own registration.
    lg_found = [_legacy_found(r["truth"], r) for r in rows]
    nw_found = [_match_label_new(r["truth"], r) for r in rows]
    out["search_own_plate_previous"] = {k: sum(1 for f in lg_found if f == k) for k in ("exact", "close", "partial")} | {"not_found": lg_found.count(None)}
    out["search_own_plate_new"] = {k: nw_found.count(k) for k in ("High-confidence candidate", "Possible match", "Uncertain reading")} | {"not_found": nw_found.count(None)}
    # False matches: every other vehicle's registration searched against this vehicle.
    lg_false = nw_false = nw_false_any = 0
    for r in rows:
        for t in truths:
            if t == r["truth"]:
                continue
            if _legacy_found(t, r) in ("exact", "close") and r["legacy"]["status"] == "read":
                lg_false += 1
            label = _match_label_new(t, r)
            nw_false += label in ("High-confidence candidate", "Possible match")
            nw_false_any += label is not None
    out["false_matches_previous_exact_or_close"] = lg_false
    out["false_matches_new_high_or_possible"] = nw_false
    out["false_matches_new_any_label"] = nw_false_any
    out["searches_for_false_matches"] = n * (n - 1)
    out["ocr_runs_per_vehicle_previous"] = round(sum(r["legacy"]["ocr_runs"] for r in rows) / n, 2)
    out["ocr_runs_per_vehicle_new"] = round(sum(r["new"]["ocr_runs"] for r in rows) / n, 2)
    out["ms_per_frame_detect_and_ocr"] = round(1000 * sum(r["seconds_per_frame"] for r in rows) / n)
    out["examples_wrong_new"] = [{"truth": r["truth"], "new": r["new"]["text"], "evidence": r["new"]["evidence"]}
                                 for r in rows if r["new"]["status"] == "read" and r["new"]["text"] != r["truth"]][:10]
    return out


# ---- workers (one plate reader per process) --------------------------------------------------

_READER: Any = None


def _reader() -> Any:
    global _READER  # noqa: PLW0603
    if _READER is None:
        from app.core.config import get_settings
        from app.video.recognition import PlateReader

        import os

        _READER = PlateReader(get_settings().video_models_dir, threads=int(os.environ.get("PLATE_THREADS", "2")))
    return _READER


def _crop_job(args: tuple[str, str, str, int]) -> dict:
    import cv2

    path, truth, condition, seed = args
    image = cv2.imread(path)
    frames = make_pass(image, image.shape[0], condition, seed)
    return {"condition": condition} | evaluate_methods(truth, _ocr_frames(_reader(), frames, detect=False))


def _photo_job(args: tuple[str, str, tuple[float, float, float, float], str, int]) -> dict:
    import cv2

    path, truth, box, condition, seed = args
    image = cv2.imread(path)
    # Only this vehicle's plate and its surroundings (one plate width / two plate heights around it):
    # some photographs show several vehicles, and the test must not score the reader on another one's plate.
    x1, y1, x2, y2 = box
    pw, ph = x2 - x1, y2 - y1
    l, t = int(max(0, x1 - pw)), int(max(0, y1 - 2 * ph))
    image = image[t : int(min(image.shape[0], y2 + 2 * ph)), l : int(min(image.shape[1], x2 + pw))].copy()
    box = (x1 - l, y1 - t, x2 - l, y2 - t)
    frames = make_pass(image, box[3] - box[1], condition, seed, plate_box=box)
    return {"condition": condition} | evaluate_methods(truth, _ocr_frames(_reader(), frames, detect=True))


def _run(jobs: list, fn: Callable, workers: int) -> list[dict]:
    import os

    os.environ.setdefault("OMP_NUM_THREADS", "2")
    with ProcessPoolExecutor(max_workers=workers) as pool:
        return list(pool.map(fn, jobs, chunksize=2))


def sequences(folder: Path, n_plates: int, conditions: list[str], workers: int) -> dict[str, Any]:
    """Real plate crops; plates for the test are taken only from those NOT used to choose OCR pre-processing."""
    with (folder / "labels.csv").open() as f:
        items = [(i, r) for i, r in enumerate(csv.DictReader(f)) if not (i % 5 == 0 and i < 1500)]
    rng = random.Random(2026)
    valid = [(i, r) for i, r in items if plates.parse(r["text"]) and plates.parse(r["text"]).corrections == 0]
    chosen = rng.sample(valid, min(n_plates, len(valid)))
    jobs = [(str(folder / r["filename"]), plates.clean(r["text"]), cond, i * 31 + k) for i, r in chosen for k, cond in enumerate(conditions)]
    t0 = time.time()
    rows = _run(jobs, _crop_job, workers)
    return _report(rows, conditions, "plate crops (zenitsu09, held-out part), plate detector bypassed", time.time() - t0)


def photos(folder: Path, conditions: list[str], workers: int) -> dict[str, Any]:
    jobs = []
    for xml in sorted((folder / "Annotations").glob("*.xml")):
        root = ET.parse(xml).getroot()
        for k, obj in enumerate(root.iter("object")):
            text = next((a.findtext("value") for a in obj.iter("attribute") if a.findtext("name") != "rotation"), None)
            if not text or not plates.parse(text):
                continue
            bb = obj.find("bndbox")
            box = tuple(float(bb.findtext(x)) for x in ("xmin", "ymin", "xmax", "ymax"))
            for j, cond in enumerate(conditions):
                jobs.append((str(folder / "images" / root.findtext("filename")), plates.clean(text), box, cond, hash((xml.name, k, j)) & 0xFFFF))
    t0 = time.time()
    rows = _run(jobs, _photo_job, workers)
    return _report(rows, conditions, "whole vehicle photographs (Dataclusterlabs), with the plate detector", time.time() - t0)


def _report(rows: list[dict], conditions: list[str], source: str, seconds: float) -> dict[str, Any]:
    by: dict[str, list[dict]] = defaultdict(list)
    for r in rows:
        by[r["condition"]].append(r)
    moving = [r for r in rows if r["condition"] not in ("stationary", "plate_cut_off")]
    return {"source": source, "frames_per_pass": FRAMES, "ocr_budget_per_vehicle": OCR_BUDGET, "wall_seconds": round(seconds),
            "conditions": {c: summarise(by[c]) for c in conditions},
            "all_moving_conditions": summarise(moving), "rows": rows}


# ---- real footage with an annotation file ----------------------------------------------------


# ---- an end-to-end drive-by video built from the labelled photographs -------------------------

SPEEDS = {"stationary": 0, "slow": 160, "fast": 800, "very_fast": 1600}  # pixels per second across a 1920-px frame


def make_video(photos_dir: Path, background: Path, out: Path, plate_width: int = 110, shutter: float = 1 / 100,
               fps: int = 25, gap: float = 2.5, seed: int = 7) -> Path:
    """A 1080p, 25 fps H.264 video in which each labelled vehicle photograph passes the camera once per speed.

    The photographs are real; the motion is SIMULATED: each photo is scaled so its plate is `plate_width`
    pixels wide, moved across a real CCTV background frame, smeared along its motion by speed x shutter
    time, given sensor noise and compressed. Writes the video and `<name>_plates.csv` (plate,start,end,condition).
    """
    import subprocess

    import cv2

    rng = random.Random(seed)
    bg = cv2.imread(str(background))
    bg = cv2.resize(bg, (1920, 1080))
    sprites = []
    for xml in sorted((photos_dir / "Annotations").glob("*.xml")):
        root = ET.parse(xml).getroot()
        if len(list(root.iter("object"))) > 1:
            continue  # a photograph of several vehicles cannot stand for one vehicle driving past
        for obj in root.iter("object"):
            text = next((a.findtext("value") for a in obj.iter("attribute") if a.findtext("name") != "rotation"), None)
            if not text or not plates.parse(text):
                continue
            bb = obj.find("bndbox")
            x1, x2 = float(bb.findtext("xmin")), float(bb.findtext("xmax"))
            y1, y2 = float(bb.findtext("ymin")), float(bb.findtext("ymax"))
            img = cv2.imread(str(photos_dir / "images" / root.findtext("filename")))
            scale = plate_width / (x2 - x1)
            img = cv2.resize(img, None, fx=scale, fy=scale, interpolation=cv2.INTER_AREA)
            # At most 640 x 640 around the plate, so every vehicle fits in the frame at the same plate size.
            cx, cy = int((x1 + x2) / 2 * scale), int((y1 + y2) / 2 * scale)
            top, left = max(0, min(cy - 380, img.shape[0] - 640)), max(0, min(cx - 320, img.shape[1] - 640))
            sprites.append((plates.clean(text), img[top : top + 640, left : left + 640].copy()))
            break  # one plate per photograph
    passes = [(t, sp, cond) for t, sp in sprites for cond in SPEEDS]
    rng.shuffle(passes)
    ff = subprocess.Popen(["ffmpeg", "-y", "-loglevel", "error", "-f", "rawvideo", "-pix_fmt", "bgr24", "-s", "1920x1080", "-r", str(fps),
                           "-i", "-", "-c:v", "libx264", "-preset", "veryfast", "-crf", "28", "-g", str(fps * 2), "-pix_fmt", "yuv420p", str(out)],
                          stdin=subprocess.PIPE)
    rows, t = [], 0.0
    noise = np.random.default_rng(seed)

    def emit(frame: np.ndarray) -> None:
        f = np.clip(frame.astype(np.int16) + noise.normal(0, 3, frame.shape).astype(np.int16), 0, 255).astype(np.uint8)
        ff.stdin.write(f.tobytes())

    for truth, sprite, cond in passes:
        h, w = sprite.shape[:2]
        speed = SPEEDS[cond]
        y = rng.randint(250, max(251, 1080 - h - 120))
        if speed:
            n = max(2, int(round(speed * shutter)))
            k = np.zeros((1, n), np.float32) + 1.0 / n
            moving = cv2.filter2D(sprite, -1, k)
            path = 1920 + w if speed >= 800 else 900
            x0 = -w if speed >= 800 else 500
            frames = int(path / speed * fps)
        else:
            moving, x0, frames = sprite, 960 - w // 2, 3 * fps
        start = t
        for i in range(frames):
            canvas = bg.copy()
            x = int(round(x0 + speed * i / fps))
            cx1, cx2 = max(0, x), min(1920, x + w)
            if cx2 > cx1:
                canvas[y : y + h, cx1:cx2] = moving[:, cx1 - x : cx2 - x]
            emit(canvas)
            t += 1 / fps
        rows.append({"plate": truth, "start_seconds": round(start, 2), "end_seconds": round(t, 2), "condition": cond})
        for _ in range(int(gap * fps)):
            emit(bg)
            t += 1 / fps
    ff.stdin.close()
    ff.wait()
    csv_path = out.with_name(out.stem + "_plates.csv")
    with csv_path.open("w", newline="") as f:
        w = csv.DictWriter(f, fieldnames=["plate", "start_seconds", "end_seconds", "condition"])
        w.writeheader()
        w.writerows(rows)
    print(f"{out}: {len(rows)} passes, {t:.0f} s; annotations in {csv_path}")
    return out


# ---- LSV-LP: real video of moving vehicles with every plate labelled in every frame ------------------


def lsv_prepare(root: Path, out: Path, fps: int = 25) -> list[Path]:
    """Turn LSV-LP frame sequences (videos/<category>/<id>/frameN.jpg + jsons/.../frameN.json) into MP4 files
    and plate annotation CSVs (plate,start_seconds,end_seconds,condition) for `app.video.benchmark run`.

    LSV-LP (Wang et al., IEEE TPAMI 2022) is for academic research only. Its plates are Chinese: the province
    character is dropped and the remaining 6-7 letters/digits are compared (run with KATHAN_PLATE_FORMAT=cn).
    """
    import subprocess

    out.mkdir(parents=True, exist_ok=True)
    made = []
    for seq in sorted((root / "videos").glob("*/*")):
        category, vid = seq.parent.name, seq.name
        frames = sorted(seq.glob("frame*.jpg"), key=lambda f: int(f.stem[5:]))
        if not frames:
            continue
        seen: dict[str, list[int]] = {}
        for f in frames:
            n = int(f.stem[5:])
            label = root / "jsons" / category / vid / f"frame{n}.json"
            if not label.exists():
                continue
            for obj in json.loads(label.read_text()).values():
                text = plates.clean(obj.get("licNumber") or "")
                text = text[:1] + text[1:].replace("O", "0").replace("I", "1")  # not used on these plates (see _parse_cn)
                if len(text) >= 6:
                    seen.setdefault(text, []).append(n)
        name = f"lsv_{category}_{vid}"
        video = out / f"{name}.mp4"
        subprocess.run(["ffmpeg", "-y", "-loglevel", "error", "-framerate", str(fps), "-start_number", str(int(frames[0].stem[5:])),
                        "-i", str(seq / "frame%d.jpg"), "-c:v", "libx264", "-crf", "20", "-pix_fmt", "yuv420p", str(video)], check=True)
        with (out / f"{name}_plates.csv").open("w", newline="") as f:
            w = csv.writer(f)
            w.writerow(["plate", "start_seconds", "end_seconds", "condition"])
            for text, ns in sorted(seen.items()):
                w.writerow([text, round((min(ns) - 1) / fps, 2), round((max(ns) - 1) / fps, 2), category])
        made.append(video)
        print(f"{video.name}: {len(frames)} frames, {len(seen)} labelled plates")
    return made


def _md(report: dict[str, Any], title: str) -> str:
    lines = [f"## {title}", "", f"Source: {report['source']}. {report['frames_per_pass']} frames per pass; at most "
             f"{report['ocr_budget_per_vehicle']} OCR runs per vehicle for both methods. **Simulated motion on real plates, not CCTV.**", ""]
    head = ("| Condition | Plate found (≥1 frame / per frame) | One frame, OCR right | One frame, reported right / wrong "
            "| Previous: read right / wrong | **New: read right / wrong** | New: own plate found (High / Possible / Uncertain / no) "
            "| False matches previous / new (High+Possible) / new (any label) | OCR runs prev / new |")
    lines += [head, "|" + "---|" * 9]
    items = list(report["conditions"].items()) + [("**all moving**", report["all_moving_conditions"])]
    for cond, s in items:
        if not s.get("vehicles"):
            continue
        own = s["search_own_plate_new"]
        lines.append(
            f"| {cond} ({s['vehicles']}) | {s['plate_found_in_at_least_one_frame_pct']} % / {s['plate_detection_recall_per_frame_pct']} % "
            f"| {s['single_frame_ocr_right_pct']} % | {s['single_frame_reported_right_pct']} / {s['single_frame_reported_wrong_pct']} % "
            f"| {s['previous_read_right_pct']} / {s['previous_read_wrong_pct']} % | **{s['new_read_right_pct']} / {s['new_read_wrong_pct']} %** "
            f"| {own['High-confidence candidate']} / {own['Possible match']} / {own['Uncertain reading']} / {own['not_found']} "
            f"| {s['false_matches_previous_exact_or_close']} / {s['false_matches_new_high_or_possible']} / {s['false_matches_new_any_label']} of {s['searches_for_false_matches']} "
            f"| {s['ocr_runs_per_vehicle_previous']} / {s['ocr_runs_per_vehicle_new']} |")
    lines += ["", "Evidence labels given by the new method (all conditions together), and how often the reading was right:", ""]
    agg: dict[str, list[int]] = defaultdict(lambda: [0, 0])
    for s in report["conditions"].values():
        for ev, v in s.get("new_by_evidence", {}).items():
            agg[ev][0] += v["vehicles"]
            agg[ev][1] += v["text_right"]
    lines += ["| Label | Vehicles | Reading right |", "|---|---|---|"]
    for ev, (k, right) in agg.items():
        lines.append(f"| {plates.EVIDENCE_LABELS[ev]} | {k} | {right} ({round(100 * right / k) if k else 0} %) |")
    return "\n".join(lines) + "\n"


def main() -> None:
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = p.add_subparsers(dest="cmd", required=True)
    s = sub.add_parser("sequences")
    s.add_argument("folder", type=Path)
    s.add_argument("--plates", type=int, default=120)
    ph = sub.add_parser("photos")
    ph.add_argument("folder", type=Path)
    for x in (s, ph):
        x.add_argument("--conditions", default=",".join(CONDITIONS))
        x.add_argument("--workers", type=int, default=4)
        x.add_argument("--md", type=Path)
        x.add_argument("--json", type=Path)
    mv = sub.add_parser("make-video")
    mv.add_argument("photos", type=Path)
    mv.add_argument("background", type=Path, help="a still frame of real CCTV (1920x1080)")
    mv.add_argument("out", type=Path)
    mv.add_argument("--plate-width", type=int, default=110)
    lp = sub.add_parser("lsv-prepare")
    lp.add_argument("root", type=Path, help="an LSV-LP folder containing videos/ and jsons/")
    lp.add_argument("out", type=Path)
    a = p.parse_args()
    if a.cmd == "lsv-prepare":
        lsv_prepare(a.root, a.out)
        return
    if a.cmd == "make-video":
        make_video(a.photos, a.background, a.out, a.plate_width)
        return
    conditions = a.conditions.split(",")
    report = sequences(a.folder, a.plates, conditions, a.workers) if a.cmd == "sequences" else photos(a.folder, conditions, a.workers)
    title = "Moving plates: plate crops" if a.cmd == "sequences" else "Moving plates: whole vehicle photographs"
    text = _md(report, title)
    print(text)
    print(json.dumps(report["all_moving_conditions"], indent=1))
    if a.md:
        a.md.write_text(text)
    if a.json:
        a.json.write_text(json.dumps(report, indent=1, default=str))


if __name__ == "__main__":
    main()
