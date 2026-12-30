"""Recognition on top of detection and tracking: number plates, appearance fingerprints and colour.

Runs in the video-worker only (OpenCV, ONNX Runtime and PyTorch). Each part is behind a small
interface so a model can be replaced without touching the rest:

- PlateReader: finds plates inside a vehicle crop and reads them.
    plate detector  open-image-models YOLOv9-t (MIT), ONNX, ~8 MB
    OCR             RapidOCR with PP-OCR models (Apache-2.0), ONNX, bundled with the package
- Embedder: turns an image of an object into a vector; similar-looking objects give close vectors.
    DINOv2 ViT-S/14 (Apache-2.0), PyTorch, ~85 MB
- colour_of: the dominant colour of a vehicle, from pixel statistics (no model).

Everything runs locally. Nothing is sent anywhere.
"""

import logging
import time
from dataclasses import dataclass, field
from pathlib import Path
from typing import Protocol

import cv2
import numpy as np

from app.video import plates

log = logging.getLogger("kathan.video.recognition")

PLATE_MODEL = "yolo-v9-t-640-license-plate-end2end"
EMBEDDER_MODEL = "dinov2_vits14"


# ---- number plates ------------------------------------------------------------------------


@dataclass
class PlateCandidate:
    """A plate the detector found, before OCR."""

    detector_confidence: float
    box: tuple[float, float, float, float]  # in the coordinates of the image given to detect()
    crop: np.ndarray
    sharpness: float  # variance of the Laplacian at a fixed plate height: low = blurred
    contrast: float  # standard deviation of grey levels: low = dark, washed out or foggy
    cut: bool = False  # the plate box touches the edge of the image: it may run off it

    @property
    def height(self) -> float:
        return self.box[3] - self.box[1]

    @property
    def quality(self) -> float:
        """How promising the plate is for OCR: detector confidence, size and sharpness (a ranking, not a probability)."""
        size = min(1.0, self.height / 32.0)
        sharp = self.sharpness / (self.sharpness + SHARPNESS_SCALE)
        light = min(1.0, self.contrast / 30.0)
        return self.detector_confidence * size * (0.3 + 0.7 * sharp) * (0.5 + 0.5 * light) * (0.3 if self.cut else 1.0)


@dataclass
class PlateRead:
    raw: str
    ocr_confidence: float
    detector_confidence: float
    box: tuple[float, float, float, float]  # in the coordinates of the image given to read()
    crop: np.ndarray
    sharpness: float = 0.0
    contrast: float = 0.0
    quality: float = 0.0
    variant: str = "plain"  # which pre-processing gave this text: plain | rec_only | enhanced
    cut: bool = False

    def as_read(self, frame: int | None = None) -> plates.Read:
        return plates.Read(self.raw, self.ocr_confidence, self.detector_confidence, frame=frame, cut=self.cut)


SHARPNESS_SCALE = 150.0  # Laplacian variance at which a plate counts as half sharp


def plate_measures(crop: np.ndarray) -> tuple[float, float]:
    """Sharpness and contrast of a plate crop, measured at a fixed height of 48 px so sizes compare."""
    if crop.size == 0:
        return 0.0, 0.0
    grey = cv2.cvtColor(crop, cv2.COLOR_BGR2GRAY) if crop.ndim == 3 else crop
    h = grey.shape[0]
    grey = cv2.resize(grey, None, fx=48 / h, fy=48 / h, interpolation=cv2.INTER_AREA if h > 48 else cv2.INTER_CUBIC)
    return round(float(cv2.Laplacian(grey, cv2.CV_64F).var()), 1), round(float(grey.std()), 1)


def enhance(plate: np.ndarray) -> np.ndarray:
    """Local contrast (CLAHE on lightness) and a mild unsharp mask, for dark, foggy or soft plates.

    This only redistributes contrast in pixels that were recorded. It cannot bring back detail
    that blur or low resolution never captured, and its output is only used if it reads as a
    valid registration and is then cross-checked against other frames like any other read.
    """
    lab = cv2.cvtColor(plate, cv2.COLOR_BGR2LAB)
    lab[:, :, 0] = cv2.createCLAHE(clipLimit=2.0, tileGridSize=(4, 4)).apply(lab[:, :, 0])
    out = cv2.cvtColor(lab, cv2.COLOR_LAB2BGR)
    soft = cv2.GaussianBlur(out, (0, 0), 1.2)
    return cv2.addWeighted(out, 1.5, soft, -0.5, 0)


class PlateReaderProtocol(Protocol):
    def read(self, image: np.ndarray) -> list[PlateRead]: ...
    def describe(self) -> dict: ...


def _reading_order(boxes: np.ndarray, texts: tuple[str, ...], scores: tuple[float, ...]) -> tuple[str, float]:
    """Join OCR lines top to bottom, then left to right (two-line plates come out in order)."""
    items = []
    for box, text, score in zip(boxes, texts, scores, strict=False):
        pts = np.asarray(box, dtype=float).reshape(-1, 2)
        items.append((pts[:, 1].mean(), pts[:, 0].min(), pts[:, 1].max() - pts[:, 1].min(), text, float(score)))
    if not items:
        return "", 0.0
    height = max(1.0, float(np.median([i[2] for i in items])))
    items.sort(key=lambda i: (round(i[0] / (height * 0.6)), i[1]))
    text = " ".join(i[3] for i in items)
    total = sum(len(i[3]) for i in items) or 1
    return text, sum(i[4] * len(i[3]) for i in items) / total


class PlateReader:
    """Find number plates in an image of a vehicle and read them."""

    def __init__(self, models_dir: Path, detector_model: str = PLATE_MODEL, min_plate_height: int = 12, enhance_fallback: bool = True,
                 threads: int | None = None) -> None:
        import onnxruntime as ort
        from open_image_models.detection.core import hub
        from open_image_models.detection.factory import create_detector
        from rapidocr import RapidOCR

        ort.set_default_logger_severity(3)
        hub.MODEL_CACHE_DIR = Path(models_dir) / "plates"  # keep the weights with KATHAN's other models
        options = ort.SessionOptions()
        options.log_severity_level = 3
        if threads:  # several readers on one machine (benchmarks): keep them from competing for every core
            options.intra_op_num_threads = threads
        self.detector = create_detector(detector_model, providers=["CPUExecutionProvider"], sess_options=options)
        params: dict = {"Global.log_level": "error"}
        if threads:
            params["EngineConfig.onnxruntime.intra_op_num_threads"] = threads
        self.engine = RapidOCR(params=params)
        self.detector_model = detector_model
        self.min_plate_height = min_plate_height
        self.enhance_fallback = enhance_fallback

    def _ocr(self, plate: np.ndarray) -> tuple[str, float]:
        text, score, _ = self._ocr_variants(plate)
        return text, score

    def _ocr_variants(self, plate: np.ndarray) -> tuple[str, float, str]:
        """Plain first; if that gives no valid registration, the same plate with contrast enhanced."""
        text, score, variant = self._ocr_once(plate)
        if plates.parse(text) is None and self.enhance_fallback:
            e_text, e_score, e_variant = self._ocr_once(enhance(plate))
            if plates.parse(e_text) is not None or (not text and e_text):
                return e_text, e_score, "enhanced" if e_variant == "plain" else f"enhanced_{e_variant}"
        return text, score, variant

    def _ocr_once(self, plate: np.ndarray) -> tuple[str, float, str]:
        """Read one plate image.

        The text finder of PP-OCR misses text that touches the image border, and small plates have
        too few pixels per character, so the plate is padded by a quarter (edge pixels repeated)
        and enlarged to 96 px high. If that gives nothing that fits a registration format, the
        recogniser alone is tried on the whole plate (it reads a single line). Measured on real
        Indian plate crops: see VIDEO_INTELLIGENCE.md.
        """
        h, w = plate.shape[:2]
        if h < 96:
            plate = cv2.resize(plate, None, fx=96 / h, fy=96 / h, interpolation=cv2.INTER_CUBIC)
            h, w = plate.shape[:2]
        p = int(max(h, w) * 0.25)
        padded = cv2.copyMakeBorder(plate, p, p, p, p, cv2.BORDER_REPLICATE)
        result = self.engine(padded, use_det=True, use_cls=True, use_rec=True)  # explicit: RapidOCR keeps the last call's mode
        text, score = _reading_order(result.boxes, result.txts, result.scores) if result.txts else ("", 0.0)
        if plates.parse(text) is None:
            single = self.engine(plate, use_det=False, use_cls=False, use_rec=True)
            if single.txts:
                alt = "".join(single.txts), float(np.mean(single.scores))
                if plates.parse(alt[0]) is not None or not text:
                    return alt[0], alt[1], "rec_only"
        return text, score, "plain"

    def detect(self, image: np.ndarray) -> list[PlateCandidate]:
        """Plates in an image of a vehicle (no OCR yet): cheap, so it can run on every sample."""
        out = []
        for det in self.detector.predict(image):
            b = det.bounding_box
            x1, y1, x2, y2 = max(0, b.x1), max(0, b.y1), min(image.shape[1], b.x2), min(image.shape[0], b.y2)
            if y2 - y1 < self.min_plate_height or x2 - x1 < self.min_plate_height * 2:
                continue  # too small to read: not worth an OCR guess
            # A little real margin around the plate, then the OCR's own padding.
            mx, my = int((x2 - x1) * 0.06), int((y2 - y1) * 0.12)
            crop = image[max(0, y1 - my) : min(image.shape[0], y2 + my), max(0, x1 - mx) : min(image.shape[1], x2 + mx)]
            sharpness, contrast = plate_measures(crop)
            cut = x1 <= 2 or y1 <= 2 or x2 >= image.shape[1] - 2 or y2 >= image.shape[0] - 2
            out.append(PlateCandidate(round(float(det.confidence), 4), (float(x1), float(y1), float(x2), float(y2)), crop, sharpness, contrast, cut))
        return out

    def ocr(self, c: PlateCandidate) -> PlateRead:
        text, score, variant = self._ocr_variants(c.crop)
        return PlateRead(text, round(score, 4), c.detector_confidence, c.box, c.crop, c.sharpness, c.contrast, round(c.quality, 4), variant, c.cut)

    def read(self, image: np.ndarray) -> list[PlateRead]:
        """Detect and read every plate in one image (reference photographs, benchmarks)."""
        return [self.ocr(c) for c in self.detect(image)]

    def read_crop(self, crop: np.ndarray) -> tuple[str, float]:
        """OCR only, on an image that is already a plate (benchmarking the reader on its own)."""
        return self._ocr(crop)

    def describe(self) -> dict:
        import importlib.metadata as md

        return {"plate_detector": self.detector_model, "ocr": "RapidOCR PP-OCR (det+cls+rec on a padded plate, rec-only fallback, contrast-enhanced fallback)",
                "fusion": "character-level vote across frames (app.video.plates.fuse)",
                "open_image_models": md.version("open-image-models"), "rapidocr": md.version("rapidocr")}


# ---- appearance fingerprints --------------------------------------------------------------


class EmbedderProtocol(Protocol):
    name: str
    dim: int
    def embed(self, images: list[np.ndarray]) -> np.ndarray: ...


class DinoEmbedder:
    """DINOv2 image features: unit vectors whose dot product measures how alike two pictures look."""

    def __init__(self, models_dir: Path, model: str = EMBEDDER_MODEL, size: int = 224) -> None:
        import torch

        hub = Path(models_dir) / "torch_hub"
        torch.hub.set_dir(str(hub))
        code = hub / "facebookresearch_dinov2_main"
        if code.is_dir():  # downloaded before: load from disk, no network needed
            self.model = torch.hub.load(str(code), model, source="local", verbose=False).eval()
        else:  # first use: the model code (GitHub) and weights (Meta's download server), once
            self.model = torch.hub.load("facebookresearch/dinov2", model, trust_repo=True, verbose=False).eval()
        self.torch = torch
        self.name = model
        self.size = size
        self.dim = int(self.model.embed_dim)
        self.mean = np.array([0.485, 0.456, 0.406], dtype=np.float32)
        self.std = np.array([0.229, 0.224, 0.225], dtype=np.float32)

    def _prepare(self, image: np.ndarray) -> np.ndarray:
        # Letterbox to a square so the object is not stretched.
        h, w = image.shape[:2]
        scale = self.size / max(h, w)
        resized = cv2.resize(image, (max(1, round(w * scale)), max(1, round(h * scale))), interpolation=cv2.INTER_AREA if scale < 1 else cv2.INTER_CUBIC)
        canvas = np.full((self.size, self.size, 3), 124, dtype=np.uint8)
        y, x = (self.size - resized.shape[0]) // 2, (self.size - resized.shape[1]) // 2
        canvas[y : y + resized.shape[0], x : x + resized.shape[1]] = resized
        rgb = cv2.cvtColor(canvas, cv2.COLOR_BGR2RGB).astype(np.float32) / 255.0
        return ((rgb - self.mean) / self.std).transpose(2, 0, 1)

    def embed(self, images: list[np.ndarray]) -> np.ndarray:
        if not images:
            return np.zeros((0, self.dim), dtype=np.float32)
        batch = self.torch.from_numpy(np.stack([self._prepare(i) for i in images]))
        with self.torch.inference_mode():
            vectors = self.model(batch).numpy().astype(np.float32)
        return vectors / np.maximum(np.linalg.norm(vectors, axis=1, keepdims=True), 1e-6)


# ---- colour --------------------------------------------------------------------------------

COLOURS = ("white", "silver/grey", "black/dark", "red", "orange", "yellow", "green", "blue", "brown")


def colour_of(image: np.ndarray) -> tuple[str | None, float]:
    """The dominant colour of the middle of a vehicle crop, and the share of pixels that have it.

    Lighting changes how colours look on camera (white in shade looks grey, dark paint reflects the
    sky, at night everything is dark), so this is a hint shown next to the picture, never proof.
    Pixels are only called coloured when clearly saturated; washed-out pixels count as white,
    grey or dark.
    """
    h, w = image.shape[:2]
    if h < 8 or w < 8:
        return None, 0.0
    centre = image[int(h * 0.2) : int(h * 0.8), int(w * 0.15) : int(w * 0.85)]
    hsv = cv2.cvtColor(centre, cv2.COLOR_BGR2HSV).reshape(-1, 3).astype(int)
    hue, sat, val = hsv[:, 0], hsv[:, 1], hsv[:, 2]
    names = np.full(len(hsv), "silver/grey", dtype=object)
    names[(sat < 40) & (val >= 170)] = "white"
    coloured = (sat >= 70) & (val >= 60)
    for name, lo, hi in (("red", 0, 8), ("orange", 8, 20), ("yellow", 20, 34), ("green", 34, 85), ("blue", 85, 130), ("red", 130, 181)):
        names[coloured & (hue >= lo) & (hue < hi)] = name
    names[coloured & (hue >= 5) & (hue < 25) & (val < 140) & (sat < 150)] = "brown"
    names[(val < 60) | ((val < 110) & (sat < 90))] = "black/dark"
    values, counts = np.unique(names, return_counts=True)
    i = int(np.argmax(counts))
    return str(values[i]), round(float(counts[i]) / len(names), 3)


# ---- one tracked vehicle --------------------------------------------------------------------


@dataclass
class Recognised:
    """What recognition found for one appearance."""

    plate_reads: list[tuple[float, int, PlateRead, plates.Plate | None]] = field(default_factory=list)  # seconds, frame, read, parsed
    consensus: plates.Consensus | None = None
    plate_stats: dict = field(default_factory=dict)  # samples searched, plates found, OCR runs, early stop
    embeddings: list[tuple[float, int, np.ndarray]] = field(default_factory=list)  # seconds, frame, vector
    colour: str | None = None
    colour_share: float = 0.0
    seconds: float = 0.0


class Recogniser:
    """Runs the plate reader, the embedder and the colour check on an appearance's sample crops."""

    def __init__(self, plate_reader: PlateReaderProtocol | None, embedder: EmbedderProtocol | None, *,
                 plate_samples: int = 6, embed_samples: int = 3, plate_candidates: int = 16) -> None:
        self.plate_reader = plate_reader
        self.embedder = embedder
        self.plate_samples = plate_samples  # most OCR runs per vehicle
        self.plate_candidates = plate_candidates  # most sample crops searched for a plate
        self.embed_samples = embed_samples

    def __call__(self, samples: list[tuple[float, int, np.ndarray]], *, read_plates: bool) -> Recognised:
        """`samples`: (seconds, frame number, crop) of the object, best first."""
        started = time.perf_counter()
        out = Recognised()
        if not samples:
            return out
        if read_plates and self.plate_reader:
            out.consensus = self._read_plates(samples, out)
        if self.embedder:
            chosen = _spread(samples, self.embed_samples)
            vectors = self.embedder.embed([c for _, _, c in chosen])
            out.embeddings = [(s, f, v) for (s, f, _), v in zip(chosen, vectors, strict=True)]
        out.colour, out.colour_share = colour_of(samples[0][2])
        out.seconds = time.perf_counter() - started
        return out


    def _read_plates(self, samples: list[tuple[float, int, np.ndarray]], out: Recognised) -> plates.Consensus:
        """Multi-frame plate reading for one tracked vehicle.

        1. Look for the plate in every sample crop (the detector is cheap).
        2. In each frame keep the most promising plate (size, sharpness, contrast, detector confidence,
           and nearness to the vehicle's horizontal centre, so a neighbour's plate at the edge loses).
        3. OCR the best frames first, at most `plate_samples` of them, and stop early once three frames
           read the same valid registration with no corrections and nothing contradicting it.
        4. Combine the reads character by character (plates.consensus / plates.fuse).
        """
        detect = getattr(self.plate_reader, "detect", None)
        if detect is None:  # a reader without a separate detector: read every sample, as before
            reads = []
            for seconds, frame, crop in samples[: self.plate_samples]:
                for r in self.plate_reader.read(crop):
                    parsed = plates.parse(r.raw)
                    out.plate_reads.append((seconds, frame, r, parsed))
                    reads.append(plates.Read(r.raw, r.ocr_confidence, r.detector_confidence, parsed, frame))
            return plates.consensus(reads)
        per_frame: list[tuple[float, float, int, PlateCandidate]] = []
        found = 0
        for seconds, frame, crop in samples[: self.plate_candidates]:
            candidates = detect(crop)
            found += len(candidates)
            if not candidates:
                continue
            w = crop.shape[1] or 1
            best = max(candidates, key=lambda c: c.quality * (1 - 0.6 * abs((c.box[0] + c.box[2]) / 2 / w - 0.5)))
            per_frame.append((best.quality, seconds, frame, best))
        per_frame.sort(key=lambda x: -x[0])
        reads: list[plates.Read] = []
        early = False
        for _, seconds, frame, cand in per_frame[: self.plate_samples]:
            r = self.plate_reader.ocr(cand)
            parsed = plates.parse(r.raw)
            out.plate_reads.append((seconds, frame, r, parsed))
            reads.append(plates.Read(r.raw, r.ocr_confidence, r.detector_confidence, parsed, frame, cut=r.cut))
            texts = [x.plate.text for x in reads if x.plate]
            if len(texts) >= 3 and len(set(texts)) == 1 and all(x.plate.corrections == 0 for x in reads if x.plate):
                early = len(reads) < min(len(per_frame), self.plate_samples)
                break
        out.plate_stats = {"samples_searched": min(len(samples), self.plate_candidates), "frames_with_plate_found": len(per_frame),
                           "plates_found": found, "ocr_runs": len(reads), "stopped_early": early}
        return plates.consensus(reads)


def _spread(samples: list[tuple[float, int, np.ndarray]], k: int) -> list[tuple[float, int, np.ndarray]]:
    """The best sample, then the ones furthest apart in time (different angles of the same object)."""
    if len(samples) <= k:
        return samples
    chosen = [samples[0]]
    rest = list(samples[1:])
    while len(chosen) < k and rest:
        far = max(rest, key=lambda s: min(abs(s[0] - c[0]) for c in chosen))
        chosen.append(far)
        rest.remove(far)
    return chosen


def describe(plate_reader: PlateReaderProtocol | None, embedder: EmbedderProtocol | None) -> dict:
    out: dict = {"colour": "HSV pixel statistics (no model)"}
    if plate_reader:
        out |= plate_reader.describe()
    if embedder:
        out |= {"embedder": embedder.name, "embedding_dim": embedder.dim}
    return out


def to_jpeg(image: np.ndarray, quality: int = 90) -> bytes:
    ok, buf = cv2.imencode(".jpg", image, [cv2.IMWRITE_JPEG_QUALITY, quality])
    return buf.tobytes() if ok else b""
