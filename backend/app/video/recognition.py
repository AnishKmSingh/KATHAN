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
class PlateRead:
    raw: str
    ocr_confidence: float
    detector_confidence: float
    box: tuple[float, float, float, float]  # in the coordinates of the image given to read()
    crop: np.ndarray

    def as_read(self) -> plates.Read:
        return plates.Read(self.raw, self.ocr_confidence, self.detector_confidence)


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

    def __init__(self, models_dir: Path, detector_model: str = PLATE_MODEL, min_plate_height: int = 12) -> None:
        import onnxruntime as ort
        from open_image_models.detection.core import hub
        from open_image_models.detection.factory import create_detector
        from rapidocr import RapidOCR

        ort.set_default_logger_severity(3)
        hub.MODEL_CACHE_DIR = Path(models_dir) / "plates"  # keep the weights with KATHAN's other models
        options = ort.SessionOptions()
        options.log_severity_level = 3
        self.detector = create_detector(detector_model, providers=["CPUExecutionProvider"], sess_options=options)
        self.ocr = RapidOCR(params={"Global.log_level": "error"})
        self.detector_model = detector_model
        self.min_plate_height = min_plate_height

    def _ocr(self, plate: np.ndarray) -> tuple[str, float]:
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
        result = self.ocr(padded, use_det=True, use_cls=True, use_rec=True)  # explicit: RapidOCR keeps the last call's mode
        text, score = _reading_order(result.boxes, result.txts, result.scores) if result.txts else ("", 0.0)
        if plates.parse(text) is None:
            single = self.ocr(plate, use_det=False, use_cls=False, use_rec=True)
            if single.txts:
                alt = "".join(single.txts), float(np.mean(single.scores))
                if plates.parse(alt[0]) is not None or not text:
                    return alt
        return text, score

    def read(self, image: np.ndarray) -> list[PlateRead]:
        out = []
        for det in self.detector.predict(image):
            b = det.bounding_box
            x1, y1, x2, y2 = max(0, b.x1), max(0, b.y1), min(image.shape[1], b.x2), min(image.shape[0], b.y2)
            if y2 - y1 < self.min_plate_height or x2 - x1 < self.min_plate_height * 2:
                continue  # too small to read: not worth an OCR guess
            # A little real margin around the plate, then the OCR's own padding.
            mx, my = int((x2 - x1) * 0.06), int((y2 - y1) * 0.12)
            crop = image[max(0, y1 - my) : min(image.shape[0], y2 + my), max(0, x1 - mx) : min(image.shape[1], x2 + mx)]
            text, score = self._ocr(crop)
            out.append(PlateRead(text, round(score, 4), round(float(det.confidence), 4), (float(x1), float(y1), float(x2), float(y2)), crop))
        return out

    def read_crop(self, crop: np.ndarray) -> tuple[str, float]:
        """OCR only, on an image that is already a plate (benchmarking the reader on its own)."""
        return self._ocr(crop)

    def describe(self) -> dict:
        import importlib.metadata as md

        return {"plate_detector": self.detector_model, "ocr": "RapidOCR PP-OCR (det+cls+rec on a padded plate, rec-only fallback)",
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
    embeddings: list[tuple[float, int, np.ndarray]] = field(default_factory=list)  # seconds, frame, vector
    colour: str | None = None
    colour_share: float = 0.0
    seconds: float = 0.0


class Recogniser:
    """Runs the plate reader, the embedder and the colour check on an appearance's sample crops."""

    def __init__(self, plate_reader: PlateReaderProtocol | None, embedder: EmbedderProtocol | None, *,
                 plate_samples: int = 6, embed_samples: int = 3) -> None:
        self.plate_reader = plate_reader
        self.embedder = embedder
        self.plate_samples = plate_samples
        self.embed_samples = embed_samples

    def __call__(self, samples: list[tuple[float, int, np.ndarray]], *, read_plates: bool) -> Recognised:
        """`samples`: (seconds, frame number, crop) of the object, best first."""
        started = time.perf_counter()
        out = Recognised()
        if not samples:
            return out
        if read_plates and self.plate_reader:
            reads = []
            for seconds, frame, crop in samples[: self.plate_samples]:
                for r in self.plate_reader.read(crop):
                    parsed = plates.parse(r.raw)
                    out.plate_reads.append((seconds, frame, r, parsed))
                    reads.append(plates.Read(r.raw, r.ocr_confidence, r.detector_confidence, parsed))
            out.consensus = plates.consensus(reads)
        if self.embedder:
            chosen = _spread(samples, self.embed_samples)
            vectors = self.embedder.embed([c for _, _, c in chosen])
            out.embeddings = [(s, f, v) for (s, f, _), v in zip(chosen, vectors, strict=True)]
        out.colour, out.colour_share = colour_of(samples[0][2])
        out.seconds = time.perf_counter() - started
        return out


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
