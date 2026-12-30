"""Faces for "Find in CCTV": find faces inside tracked people and turn them into comparable vectors.

Models (OpenCV Zoo, run locally on the CPU in the video-worker; nothing is sent anywhere):
- YuNet (face_detection_yunet_2023mar.onnx, MIT licence): finds faces and five landmarks.
- SFace (face_recognition_sface_2021dec.onnx, Apache-2.0): a 128-number vector per aligned face.
  Two faces are compared by cosine similarity; the published threshold for "same person" is 0.363.

A similarity score is never an identification. It ranks moments for an investigator to look at.

Small CCTV faces are enlarged before detection and before the vector is made (SFace works on a
112 x 112 aligned crop). Faces narrower than the configured minimum, measured in pixels of the
original frame, are counted but not used: too few real pixels to compare honestly.

Swap the models by implementing FaceModelProtocol; the worker and the search only use that.
"""

from dataclasses import dataclass, field
from pathlib import Path
from typing import Protocol

import cv2
import numpy as np

DETECTOR_FILE = "face_detection_yunet_2023mar.onnx"
RECOGNISER_FILE = "face_recognition_sface_2021dec.onnx"
MODEL_FILES = {  # name -> (download URL, SHA-256): official OpenCV Zoo files, checked after download
    DETECTOR_FILE: (
        "https://github.com/opencv/opencv_zoo/raw/main/models/face_detection_yunet/face_detection_yunet_2023mar.onnx",
        "8f2383e4dd3cfbb4553ea8718107fc0423210dc964f9f4280604804ed2552fa4",
    ),
    RECOGNISER_FILE: (
        "https://github.com/opencv/opencv_zoo/raw/main/models/face_recognition_sface/face_recognition_sface_2021dec.onnx",
        "0ba9fbfa01b5270c96627c4ef784da859931e02f04419c829e83484087c34e79",
    ),
}
SFACE_THRESHOLD = 0.363  # cosine similarity; published with the model (OpenCV Zoo face_recognition_sface)
DETECT_SCORE = 0.7  # lowest YuNet face score accepted
REGION_SIDE = 480  # a person's head region is enlarged to about this many pixels (at most MAX_SCALE times)
MAX_SCALE = 4.0


@dataclass
class Face:
    box: tuple[float, float, float, float]  # x1, y1, x2, y2 in pixels of the original image
    width_px: float  # face width in the original image
    score: float  # YuNet confidence that this is a face
    frontal: float  # 0..1, from the landmarks (1 = looking at the camera)
    sharpness: float  # variance of the Laplacian of the aligned face
    quality: float  # 0..1, used to keep the best faces of a track
    vector: np.ndarray | None = None  # unit length; None when the face was too small to use
    crop: np.ndarray | None = field(default=None, repr=False)  # enlarged face with some margin (BGR), for review


class FaceModelProtocol(Protocol):
    name: str
    min_face_px: int

    def faces_in_person(self, frame: np.ndarray, box: tuple[float, float, float, float]) -> tuple[Face | None, str]: ...
    def faces_in_photo(self, image: np.ndarray) -> tuple[list[Face], str]: ...
    def describe(self) -> dict: ...


def cosine(a: np.ndarray, b: np.ndarray) -> float:
    return float(np.dot(a, b) / ((np.linalg.norm(a) * np.linalg.norm(b)) or 1.0))


def _frontal(landmarks: np.ndarray) -> float:
    """How directly the face looks at the camera: the nose sits midway between the eyes when frontal."""
    right_eye, left_eye, nose = landmarks[0], landmarks[1], landmarks[2]
    eye_distance = float(np.linalg.norm(left_eye - right_eye))
    if eye_distance < 1e-3:
        return 0.0
    offset = abs(float(nose[0] - (right_eye[0] + left_eye[0]) / 2)) / eye_distance
    return max(0.0, min(1.0, 1.0 - 2.0 * offset))


def _quality(width_px: float, frontal: float, sharpness: float) -> float:
    size = min(1.0, width_px / 64.0)
    sharp = min(1.0, float(np.log1p(sharpness) / np.log1p(500.0)))
    return round(0.45 * size + 0.35 * frontal + 0.20 * sharp, 4)


class YuNetSFace:
    """YuNet face detection + SFace face vectors (OpenCV)."""

    name = "sface_2021dec"

    def __init__(self, models_dir: Path, min_face_px: int = 24, detect_score: float = DETECT_SCORE) -> None:
        folder = Path(models_dir) / "faces"
        self.detector = cv2.FaceDetectorYN.create(str(folder / DETECTOR_FILE), "", (320, 320), detect_score, 0.3, 5000)
        self.recogniser = cv2.FaceRecognizerSF.create(str(folder / RECOGNISER_FILE), "")
        self.min_face_px = min_face_px
        self.detect_score = detect_score

    def _detect(self, image: np.ndarray) -> np.ndarray:
        h, w = image.shape[:2]
        self.detector.setInputSize((w, h))
        _, rows = self.detector.detect(image)
        return rows if rows is not None else np.zeros((0, 15), dtype=np.float32)

    def _make(self, enlarged: np.ndarray, row: np.ndarray, scale: float, origin: tuple[float, float]) -> Face:
        x, y, w, h = (float(v) for v in row[:4])
        width_px = w / scale
        box = (origin[0] + x / scale, origin[1] + y / scale, origin[0] + (x + w) / scale, origin[1] + (y + h) / scale)
        landmarks = row[4:14].reshape(5, 2)
        aligned = self.recogniser.alignCrop(enlarged, row)
        sharpness = float(cv2.Laplacian(cv2.cvtColor(aligned, cv2.COLOR_BGR2GRAY), cv2.CV_64F).var())
        frontal = _frontal(landmarks)
        face = Face(box=tuple(round(v, 1) for v in box), width_px=round(width_px, 1), score=round(float(row[14]), 4),
                    frontal=round(frontal, 3), sharpness=round(sharpness, 1), quality=_quality(width_px, frontal, sharpness))
        if width_px >= self.min_face_px:
            vector = self.recogniser.feature(aligned).flatten().astype(np.float32)
            face.vector = vector / (np.linalg.norm(vector) or 1.0)
            eh, ew = enlarged.shape[:2]
            mx, my = w * 0.35, h * 0.35
            face.crop = enlarged[max(0, int(y - my)) : min(eh, int(y + h + my)), max(0, int(x - mx)) : min(ew, int(x + w + mx))].copy()
        return face

    def faces_in_person(self, frame: np.ndarray, box: tuple[float, float, float, float]) -> tuple[Face | None, str]:
        """The face of one tracked person, looked for in the upper part of their box.

        Returns (face, reason): reason is "ok", "too_small" (a face was found but is narrower than
        the minimum; face.vector is None) or "none" (no face found: turned away, hidden, too small
        or blurred to detect).
        """
        fh, fw = frame.shape[:2]
        x1, y1, x2, y2 = box
        bw, bh = x2 - x1, y2 - y1
        if bw < 4 or bh < 4:
            return None, "none"
        # The head is in the top part of the box; a little extra room for heads cut off by the box.
        rx1, rx2 = max(0, int(x1 - 0.15 * bw)), min(fw, int(x2 + 0.15 * bw))
        ry1, ry2 = max(0, int(y1 - 0.08 * bh)), min(fh, int(y1 + 0.6 * bh))
        region = frame[ry1:ry2, rx1:rx2]
        if region.size == 0:
            return None, "none"
        scale = min(MAX_SCALE, max(1.0, REGION_SIDE / max(region.shape[:2])))
        enlarged = cv2.resize(region, None, fx=scale, fy=scale, interpolation=cv2.INTER_CUBIC) if scale > 1 else region
        rows = self._detect(enlarged)
        # Only a face whose centre lies inside this person's own box (not a neighbour's face at the edge).
        best = None
        for row in rows:
            cx = rx1 + (row[0] + row[2] / 2) / scale
            cy = ry1 + (row[1] + row[3] / 2) / scale
            if not (x1 <= cx <= x2 and y1 <= cy <= y1 + 0.6 * bh):
                continue
            rank = float(row[14]) * float(row[2])
            if best is None or rank > best[0]:
                best = (rank, row)
        if best is None:
            return None, "none"
        face = self._make(enlarged, best[1], scale, (rx1, ry1))
        return face, ("ok" if face.vector is not None else "too_small")

    def faces_in_photo(self, image: np.ndarray) -> tuple[list[Face], str]:
        """Every face in a reference photograph, largest first, and whether the largest is usable.

        reason: "ok" (the largest face has a vector), "too_small" or "none" (no face found).
        """
        scale = min(MAX_SCALE, max(1.0, 640 / max(image.shape[:2])))
        enlarged = cv2.resize(image, None, fx=scale, fy=scale, interpolation=cv2.INTER_CUBIC) if scale > 1 else image
        rows = self._detect(enlarged)
        if len(rows) == 0:
            return [], "none"
        faces = sorted((self._make(enlarged, row, scale, (0.0, 0.0)) for row in rows), key=lambda f: -f.width_px)
        return faces, ("ok" if faces[0].vector is not None else "too_small")

    def describe(self) -> dict:
        return {"detector": DETECTOR_FILE, "recogniser": RECOGNISER_FILE, "opencv": cv2.__version__,
                "min_face_px": self.min_face_px, "detect_score": self.detect_score, "threshold": SFACE_THRESHOLD}


def to_jpeg(image: np.ndarray, quality: int = 90) -> bytes:
    ok, data = cv2.imencode(".jpg", image, [cv2.IMWRITE_JPEG_QUALITY, quality])
    if not ok:
        raise ValueError("Could not encode the face image.")
    return data.tobytes()


class TrackFaces:
    """Keeps the best faces of one track (by quality) and counts what was seen, for honest reporting."""

    def __init__(self, keep: int) -> None:
        self.keep = keep
        self.frames_checked = 0
        self.faces_found = 0  # faces detected, usable or not
        self.too_small = 0
        self.largest_px = 0.0
        self.best: list[tuple[int, float, Face]] = []  # (frame_number, seconds, face)

    def add(self, frame_number: int, seconds: float, face: Face | None, reason: str) -> None:
        self.frames_checked += 1
        if face is None:
            return
        self.faces_found += 1
        self.largest_px = max(self.largest_px, face.width_px)
        if reason == "too_small":
            self.too_small += 1
            return
        self.best.append((frame_number, seconds, face))
        self.best.sort(key=lambda item: -item[2].quality)
        for dropped in self.best[self.keep :]:
            dropped[2].crop = None  # free the image
        del self.best[self.keep :]
