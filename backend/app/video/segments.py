"""Turn tracked detections into appearances: continuous stretches of time in which one track was seen.

Pure Python, so it is tested without OpenCV or a model.
"""

from collections import Counter
from dataclasses import dataclass, field
from typing import Any

from app.video.labels import DETECTED_CLASSES

_CATEGORY = {label: category for category, label in DETECTED_CLASSES.values()}


@dataclass
class Box:
    """One tracked bounding box in one analysed frame."""

    track_id: int
    frame_number: int
    seconds: float
    label: str
    confidence: float
    box: tuple[float, float, float, float]  # x1, y1, x2, y2 in pixels

    @property
    def area(self) -> float:
        x1, y1, x2, y2 = self.box
        return max(0.0, x2 - x1) * max(0.0, y2 - y1)


@dataclass
class Segment:
    """An appearance in the making. `images` holds the JPEGs of its best box, encoded when it was seen."""

    track_id: int
    boxes: list[Box] = field(default_factory=list)
    best: Box | None = None
    best_score: float = -1.0
    images: dict[str, bytes] = field(default_factory=dict)  # "crop", "frame"
    # Best few crops kept for recognition (number plates, appearance), as (score, seconds, frame, image).
    samples: list[tuple[float, float, int, Any]] = field(default_factory=list)
    finalised: bool = False  # the track has been gone long enough: this segment will not grow
    recognised: Any = None  # what recognition found (app.video.recognition.Recognised)

    @property
    def label(self) -> str:
        """The class the detector gave this track most often (it can waver, e.g. car / truck)."""
        return Counter(b.label for b in self.boxes).most_common(1)[0][0]

    @property
    def category(self) -> str:
        return _CATEGORY.get(self.label, "object")

    def wants_sample(self, score: float, keep: int) -> bool:
        return keep > 0 and (len(self.samples) < keep or score > self.samples[-1][0])

    def add_sample(self, score: float, seconds: float, frame: int, image: Any, keep: int) -> None:
        self.samples.append((score, seconds, frame, image))
        self.samples.sort(key=lambda s: -s[0])
        del self.samples[keep:]

    @property
    def start(self) -> Box:
        return self.boxes[0]

    @property
    def end(self) -> Box:
        return self.boxes[-1]


def box_score(box: Box, frame_area: float) -> float:
    """Which box makes the best thumbnail: confident and large."""
    return box.confidence * (box.area / frame_area) ** 0.5 if frame_area else box.confidence


class SegmentBuilder:
    """Feed boxes in frame order; a track unseen for more than `gap_seconds` starts a new segment."""

    def __init__(self, gap_seconds: float, frame_area: float) -> None:
        self.gap = gap_seconds
        self.frame_area = frame_area
        self.open: dict[int, Segment] = {}
        self.closed: list[Segment] = []

    def add(self, box: Box) -> tuple[Segment, bool]:
        """Returns the box's segment and whether this box is now its best one (time to save images)."""
        seg = self.open.get(box.track_id)
        if seg and box.seconds - seg.end.seconds > self.gap:
            self.closed.append(seg)
            seg = None
        if seg is None:
            seg = self.open[box.track_id] = Segment(box.track_id)
        seg.boxes.append(box)
        score = box_score(box, self.frame_area)
        improved = score > seg.best_score
        if improved:
            seg.best, seg.best_score = box, score
        return seg, improved

    def ready(self, now_seconds: float) -> list[Segment]:
        """Segments that can no longer grow (their track has been unseen for more than the gap), once each."""
        out = []
        for seg in [*self.closed, *self.open.values()]:
            if not seg.finalised and now_seconds - seg.end.seconds > self.gap:
                seg.finalised = True
                out.append(seg)
        return out

    def pending(self) -> list[Segment]:
        """Segments not yet handed out by ready(): at the end of the video, all of them can be finalised."""
        out = [seg for seg in [*self.closed, *self.open.values()] if not seg.finalised]
        for seg in out:
            seg.finalised = True
        return out

    @staticmethod
    def keeps(seg: Segment, min_boxes: int = 2, keep_single_above: float = 0.5) -> bool:
        return len(seg.boxes) >= min_boxes or seg.boxes[0].confidence >= keep_single_above

    def finish(self, min_boxes: int = 2, keep_single_above: float = 0.5) -> tuple[list[Segment], int]:
        """All segments in order of first appearance, and how many were dropped as too brief to trust.

        A segment seen in a single analysed frame is kept only when the detector was fairly sure.
        """
        everything = self.closed + list(self.open.values())
        self.closed, self.open = [], {}
        kept = [s for s in everything if self.keeps(s, min_boxes, keep_single_above)]
        kept.sort(key=lambda s: (s.start.seconds, s.track_id))
        return kept, len(everything) - len(kept)
