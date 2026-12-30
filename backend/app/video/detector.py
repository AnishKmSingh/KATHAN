"""Object detection + multi-object tracking. Only this module knows about Ultralytics.

To use another model, write a class with the same `update(frame)` / `describe()` methods.
"""

import os
import tempfile
from pathlib import Path
from typing import Any, Protocol

import numpy as np

from app.video.labels import DETECTED_CLASSES


class Tracker(Protocol):
    def update(self, frame: np.ndarray) -> list[tuple[int, str, float, tuple[float, float, float, float]]]:
        """Tracked objects in this frame: (track_id, label, confidence, (x1, y1, x2, y2))."""

    def describe(self) -> dict[str, Any]: ...


def disable_ultralytics_telemetry() -> None:
    """Ultralytics sends anonymous usage events by default. KATHAN keeps everything local."""
    from ultralytics import settings

    off = {"sync": False, "clearml": False, "comet": False, "dvc": False, "mlflow": False, "raytune": False,
           "tensorboard": False, "wandb": False, "vscode_msg": False, "openvino_msg": False}
    settings.update({k: v for k, v in off.items() if k in settings})


def model_path(models_dir: Path, name: str) -> Path:
    path = Path(name)
    return path if path.is_absolute() else models_dir / name


def _tracker_yaml(track_frames: int) -> str:
    """ByteTrack settings of this Ultralytics version, with how many analysed frames a lost track is kept."""
    import ultralytics
    import yaml

    default = Path(ultralytics.__file__).parent / "cfg" / "trackers" / "bytetrack.yaml"
    cfg = yaml.safe_load(default.read_text())
    cfg["track_buffer"] = max(1, track_frames)
    fd, path = tempfile.mkstemp(prefix="kathan_bytetrack_", suffix=".yaml")
    with os.fdopen(fd, "w") as f:
        yaml.safe_dump(cfg, f)
    return path


def detect_objects(weights: Path, image: np.ndarray, *, image_size: int = 960, confidence: float = 0.25,
                   device: str = "cpu") -> list[tuple[str, float, tuple[float, float, float, float]]]:
    """Objects of the detected classes in one still image (a reference photograph): (label, confidence, box)."""
    from ultralytics import YOLO

    disable_ultralytics_telemetry()
    classes = sorted(DETECTED_CLASSES)
    result = YOLO(str(weights)).predict(image, imgsz=image_size, conf=confidence, classes=classes, device=device, verbose=False)[0]
    if result.boxes is None:
        return []
    return [
        (DETECTED_CLASSES[c][1], float(s), tuple(map(float, b)))
        for c, s, b in zip(result.boxes.cls.int().tolist(), result.boxes.conf.tolist(), result.boxes.xyxy.tolist(), strict=True)
    ]


class YoloByteTrack:
    """Ultralytics YOLO detector with the ByteTrack tracker, fed one frame at a time in video order."""

    def __init__(self, weights: Path, *, image_size: int, confidence: float, track_frames: int, device: str = "cpu") -> None:
        from ultralytics import YOLO

        disable_ultralytics_telemetry()
        if not weights.is_file():
            raise FileNotFoundError(f"Model weights not found: {weights}. Run: python -m app.video.models download")
        self.weights = weights
        self.model = YOLO(str(weights))
        self.image_size = image_size
        self.confidence = confidence
        self.device = device
        self.track_frames = track_frames
        self.tracker_cfg = _tracker_yaml(track_frames)
        self.classes = sorted(DETECTED_CLASSES)
        self.names = {i: DETECTED_CLASSES[i][1] for i in self.classes}

    def update(self, frame: np.ndarray) -> list[tuple[int, str, float, tuple[float, float, float, float]]]:
        result = self.model.track(
            frame, persist=True, tracker=self.tracker_cfg, imgsz=self.image_size, conf=self.confidence,
            classes=self.classes, device=self.device, verbose=False,
        )[0]
        boxes = result.boxes
        if boxes is None or boxes.id is None:
            return []
        ids = boxes.id.int().tolist()
        cls = boxes.cls.int().tolist()
        conf = boxes.conf.tolist()
        xyxy = boxes.xyxy.tolist()
        return [(i, self.names.get(c, str(c)), float(s), tuple(map(float, b))) for i, c, s, b in zip(ids, cls, conf, xyxy, strict=True)]

    def describe(self) -> dict[str, Any]:
        import torch
        import ultralytics

        return {
            "detector": "Ultralytics YOLO",
            "weights": self.weights.name,
            "tracker": "ByteTrack",
            "track_buffer_frames": self.track_frames,
            "image_size": self.image_size,
            "confidence": self.confidence,
            "device": self.device,
            "torch_threads": torch.get_num_threads(),  # Ultralytics chooses this (all cores but one, at most 8)
            "ultralytics": ultralytics.__version__,
            "torch": torch.__version__,
            "classes": [DETECTED_CLASSES[i][1] for i in self.classes],
        }
