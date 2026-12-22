"""Turn tracked detections into appearances: continuous stretches of time in which one track was seen.

Pure Python, so it is tested without OpenCV or a model.
"""

from collections import Counter
from dataclasses import dataclass, field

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

    @property
    def label(self) -> str:
        """The class the detector gave this track most often (it can waver, e.g. car / truck)."""
        return Counter(b.label for b in self.boxes).most_common(1)[0][0]

    @property
    def category(self) -> str:
        return _CATEGORY.get(self.label, "object")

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

    def finish(self, min_boxes: int = 2, keep_single_above: float = 0.5) -> tuple[list[Segment], int]:
        """All segments in order of first appearance, and how many were dropped as too brief to trust.

        A segment seen in a single analysed frame is kept only when the detector was fairly sure.
        """
        everything = self.closed + list(self.open.values())
        self.closed, self.open = [], {}
        kept = [s for s in everything if len(s.boxes) >= min_boxes or s.boxes[0].confidence >= keep_single_above]
        kept.sort(key=lambda s: (s.start.seconds, s.track_id))
        return kept, len(everything) - len(kept)
