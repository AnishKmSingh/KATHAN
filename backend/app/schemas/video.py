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
    # Recognition (stage 2 analyses of vehicles); all None when it did not run.
    plate_status: str | None = None
    plate_text: str | None = None
    plate_partial: str | None = None
    plate_confidence: float | None = None
    plate_support: int | None = None
    plate_reads: int | None = None
    plate_corrections: int | None = None
    plate_alternatives: list[str] | None = None
    plate_seconds: float | None = None
    has_plate_crop: bool = False
    # Multi-frame plate evidence (None for analyses made before it existed).
    plate_evidence: str | None = None  # high | possible | uncertain | insufficient
    plate_evidence_label: str | None = None  # the same, in words
    plate_masked: str | None = None  # '?' where frames did not agree
    plate_frames: int | None = None  # frames combined into the reading
    plate_frames_with_plate: int | None = None
    plate_agreement: float | None = None  # weakest character's share of the vote (not a probability)
    plate_characters: list[dict] | None = None
    plate_detector_confidence: float | None = None
    plate_recovered: bool | None = None
    colour: str | None = None
    colour_share: float | None = None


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


class TrackBox(BaseModel):
    seconds: float
    box: list[float]  # x1, y1, x2, y2 in pixels of the original frame


class AppearanceTrackOut(BaseModel):
    """Where one tracked person or vehicle is in each analysed frame, so a match can be outlined in the player."""

    appearance_id: str
    number: int
    label: str
    start_seconds: float
    end_seconds: float
    width: int | None
    height: int | None
    # Seconds either side of an analysed frame in which its box is still drawn (half the sampling interval).
    tolerance: float
    boxes: list[TrackBox]
    face: TrackBox | None = None  # the face used for a face-match score


class ReviewRequest(BaseModel):
    status: Literal["confirmed", "rejected", "needs_review", "unreviewed"]
    note: str = Field(default="", max_length=1000)


class ClipRequest(BaseModel):
    before: float = Field(default=5, ge=0, le=60)
    after: float = Field(default=5, ge=0, le=60)


# ---- target search (stage 2) -----------------------------------------------------------------

TargetKind = Literal["vehicle", "person", "object"]


class TargetUpdate(BaseModel):
    title: str | None = Field(default=None, min_length=1, max_length=200)
    registration: str | None = Field(default=None, max_length=24)
    colour: str | None = Field(default=None, max_length=20)
    make_model: str | None = Field(default=None, max_length=120)
    notes: str | None = Field(default=None, max_length=4000)


class TargetOut(ORMModel):
    id: str
    case_id: str
    kind: str
    title: str
    registration: str | None
    registration_display: str | None = None
    colour: str | None
    make_model: str | None
    notes: str | None
    created_at: datetime
    updated_at: datetime | None
    created_by_name: str | None = None
    reference_status: str
    reference_filename: str | None
    reference_sha256: str | None
    reference_error: str | None
    reference_label: str | None
    reference_box: list[float] | None
    reference_plate: str | None
    reference_colour: str | None
    reference_processed_at: datetime | None
    has_reference: bool = False
    has_reference_object: bool = False
    confirmed: int = 0
    rejected: int = 0


class TargetSearchRequest(BaseModel):
    video_ids: list[str] | None = None  # None = every analysed video of the case
    visual_limit: int = Field(default=30, ge=1, le=200)


class VideoRef(BaseModel):
    id: str
    evidence_code: str
    label: str
    title: str
    camera_id: str | None
    camera_location: str | None
    job_id: str | None
    analysed: bool
    recognition: bool  # whether the analysis read plates and fingerprints (re-analyse otherwise)
    vehicles: int = 0
    plates_read: int = 0


class TargetReviewOut(BaseModel):
    status: str
    note: str | None
    reviewed_by_name: str | None
    reviewed_at: datetime


class TargetMatch(BaseModel):
    appearance: AppearanceOut
    video: VideoRef
    plate_match: str | None = None  # exact | close | partial
    plate_detail: str | None = None
    plate_distance: float | None = None
    # The registration match as a whole: High-confidence candidate | Possible match | Uncertain reading.
    # A rule over the evidence (see app.services.video_targets.match_label), not a calibrated probability.
    match_label: str | None = None
    similarity: float | None = None  # cosine similarity of appearance fingerprints, -1..1 (not a probability)
    similarity_band: str | None = None  # high | medium | low
    colour_agrees: bool | None = None  # None when either colour is unknown
    review: TargetReviewOut | None = None


class TargetResults(BaseModel):
    target: TargetOut
    videos: list[VideoRef]
    registration_searched: str | None
    registration_matches: list[TargetMatch]
    visual_matches: list[TargetMatch]
    confirmed: list[TargetMatch]
    vehicles_compared: int
    notes: list[str]


class PlateSearchRequest(BaseModel):
    registration: str = Field(min_length=4, max_length=24)
    video_ids: list[str] | None = None


class PlateSearchResults(BaseModel):
    registration_searched: str
    videos: list[VideoRef]
    matches: list[TargetMatch]
    vehicles_compared: int
    plates_read: int
    # Vehicles on which no plate could be read well enough: they can neither be matched nor ruled out.
    insufficient_evidence: int = 0


class PlateReadOut(ORMModel):
    """One frame's OCR observation of a vehicle's plate."""

    id: int
    frame_number: int
    seconds: float
    raw: str
    text: str | None
    corrections: int | None
    ocr_confidence: float
    detector_confidence: float
    sharpness: float | None = None
    contrast: float | None = None
    quality: float | None = None
    variant: str | None = None
    used: bool | None = None
    has_crop: bool = False


class TargetReviewRequest(BaseModel):
    appearance_id: str
    status: Literal["confirmed", "rejected", "needs_review", "unreviewed"]
    note: str = Field(default="", max_length=1000)


# ---- Find in CCTV (faces) ----------------------------------------------------------------------


class FaceReviewOut(BaseModel):
    status: Literal["confirmed", "rejected", "needs_review"]
    note: str | None
    reviewed_by_name: str | None
    reviewed_at: datetime


class FaceReferenceOut(BaseModel):
    status: str  # pending | ready | failed
    error: str | None
    face_width_px: float | None
    faces_in_photo: int | None


class FaceVideoOut(BaseModel):
    evidence_id: str
    evidence_code: str
    title: str
    camera_id: str | None
    camera_location: str | None
    has_recording_start: bool
    status: str  # ready | not_analysed | not_indexed | indexing | failed
    message: str | None
    tracks: int
    tracks_without_face: int


class FaceMomentBase(BaseModel):
    appearance_id: str
    evidence_id: str
    evidence_code: str
    video_title: str
    camera_id: str | None
    camera_location: str | None
    start_seconds: float
    end_seconds: float
    recorded_start: datetime | None
    recorded_end: datetime | None


class FaceMomentOut(FaceMomentBase):
    face_id: int
    face_seconds: float
    face_width_px: float
    score: float
    strength: Literal["possible", "weak"]
    faces_used: int
    review: FaceReviewOut | None


class NoFaceMomentOut(FaceMomentBase):
    frames_checked: int
    faces_too_small: int
    largest_face_px: float
    reason: str


class SightingsEvidenceOut(BaseModel):
    evidence_id: str
    evidence_code: str
    version: int
    records: int
    sha256: str


class FaceSearchOut(BaseModel):
    person_id: str
    person_name: str
    notice: str
    threshold: float
    min_face_px: int
    reference: FaceReferenceOut | None
    videos: list[FaceVideoOut]
    moments: list[FaceMomentOut]
    no_usable_face: list[NoFaceMomentOut]
    sightings_evidence: SightingsEvidenceOut | None


class FaceReviewRequest(BaseModel):
    appearance_id: str
    status: Literal["confirmed", "rejected", "needs_review", "unreviewed"]
    note: str = Field(default="", max_length=2000)
    score: float | None = None


class FaceReviewResult(BaseModel):
    status: str
    sightings_evidence: SightingsEvidenceOut | None
