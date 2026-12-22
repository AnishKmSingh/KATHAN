"""AI Video Intelligence: request and response shapes."""

from datetime import datetime
from typing import Any, Literal

from pydantic import BaseModel, Field

from app.schemas.common import ORMModel

JobStatus = Literal["queued", "running", "completed", "failed", "cancelled"]
ReviewStatus = Literal["unreviewed", "confirmed", "rejected", "needs_review"]


class WorkerStatus(BaseModel):
    online: bool
    name: str | None = None
    last_seen: datetime | None = None
    details: dict[str, Any] = {}
    queued_jobs: int = 0


class JobOut(ORMModel):
    id: str
    case_id: str
    evidence_item_id: str
    kind: str
    status: JobStatus
    stage: str
    settings: dict[str, Any]
    params: dict[str, Any]
    cancel_requested: bool
    video_info: dict[str, Any] | None
    frames_total: int | None
    frames_read: int
    frames_analysed: int
    attempts: int
    created_at: datetime
    started_at: datetime | None
    finished_at: datetime | None
    progress_at: datetime | None
    error: str | None
    source_sha256: str
    hash_before_ok: bool | None
    hash_after_ok: bool | None
    stats: dict[str, Any]
    has_playable_copy: bool = False
    has_output: bool = False
    output_sha256: str | None
    requested_by_name: str | None = None
    # Measured, not estimated: only set once enough of the video has been read to know the speed.
    percent: float | None = None
    seconds_remaining: float | None = None
    counts: dict[str, int] = {}


class VideoOut(BaseModel):
    """A video evidence item with its latest analysis."""

    id: str
    evidence_code: str
    label: str
    title: str
    original_filename: str
    file_type: str
    file_size: int
    sha256: str
    camera_id: str | None
    camera_location: str | None
    recording_started_at: datetime | None
    created_at: datetime
    approval_status: str
    analysis: JobOut | None = None
    active_job: JobOut | None = None


class StartAnalysis(BaseModel):
    """Optional overrides of the configured analysis settings."""

    sample_fps: float | None = Field(default=None, gt=0, le=30)
    model: Literal["yolo26n.pt", "yolo26s.pt", "yolo26m.pt"] | None = None
    image_size: Literal[640, 960, 1280] | None = None


class AppearanceOut(ORMModel):
    id: str
    job_id: str
    evidence_item_id: str
    number: int
    track_id: int
    category: str
    label: str
    start_seconds: float
    end_seconds: float
    start_frame: int
    end_frame: int
    detection_count: int
    max_confidence: float
    mean_confidence: float
    best_frame: int
    best_seconds: float
    best_box: list[float]
    review_status: ReviewStatus
    reviewed_at: datetime | None
    review_note: str | None
    reviewed_by_name: str | None = None
    # Real date and time, only when the investigator entered the camera's recording start.
    recorded_start: datetime | None = None
    recorded_end: datetime | None = None
    has_crop: bool = False
    has_frame: bool = False
    explanation: str = ""


class AppearancePage(BaseModel):
    total: int
    counts: dict[str, int]  # per label, for the whole analysis (not just this page)
    items: list[AppearanceOut]


class DetectionOut(BaseModel):
    appearance_id: str
    track_id: int
    frame_number: int
    seconds: float
    label: str
    confidence: float
    box: list[float]


class ReviewRequest(BaseModel):
    status: Literal["confirmed", "rejected", "needs_review", "unreviewed"]
    note: str = Field(default="", max_length=1000)


class ClipRequest(BaseModel):
    before: float = Field(default=5, ge=0, le=60)
    after: float = Field(default=5, ge=0, le=60)
