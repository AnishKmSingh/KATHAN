from datetime import datetime
from typing import Annotated, Any, Literal

from pydantic import BaseModel, StringConstraints

from app.schemas.common import ORMModel

EvidenceCategory = Literal["gps", "call", "wifi", "device", "cctv", "video", "other"]


class EvidenceRecordOut(ORMModel):
    id: str
    evidence_item_id: str
    case_id: str
    row_index: int
    record_type: str
    timestamp: datetime | None
    timestamp_text: str | None
    device_id: str | None
    phone_from: str | None
    phone_to: str | None
    direction: str | None
    duration_seconds: int | None
    latitude: float | None
    longitude: float | None
    accuracy_m: float | None
    location_label: str | None
    event: str | None
    description: str | None
    raw: dict[str, Any]
    parse_warnings: list[str]


class EvidenceItemOut(ORMModel):
    id: str
    case_id: str
    case_number: str | None = None
    evidence_code: str
    version: int
    approval_status: str
    is_current: bool
    category: str
    title: str
    source_description: str
    original_filename: str
    file_type: str
    mime_type: str | None
    file_size: int
    sha256: str
    processing_status: str
    processing_notes: list[str]
    record_count: int
    rejected_row_count: int
    earliest_timestamp: datetime | None
    latest_timestamp: datetime | None
    period_from: datetime | None = None  # entered by an investigator
    period_to: datetime | None = None
    is_synthetic: bool
    created_at: datetime
    uploaded_by_name: str | None = None
    camera_id: str | None = None
    camera_location: str | None = None
    recording_started_at: datetime | None = None


class EvidenceItemDetail(EvidenceItemOut):
    text_preview: str | None


def _line(max_length: int, min_length: int = 0):  # noqa: ANN202
    return Annotated[str, StringConstraints(strip_whitespace=True, min_length=min_length, max_length=max_length)]


class EvidenceUpdate(BaseModel):
    """Only the fields that are sent are changed. The file itself cannot be changed here."""

    title: _line(255, 1) = ""
    source_description: _line(5000) = ""
    category: EvidenceCategory = "other"
    period_from: datetime | None = None
    period_to: datetime | None = None
    camera_id: _line(100) | None = None
    camera_location: _line(255) | None = None
    recording_started_at: datetime | None = None

    model_config = {"extra": "forbid"}


class EvidenceVersion(BaseModel):
    id: str
    version: int
    approval_status: str
    is_current: bool
    original_filename: str
    category: str
    file_size: int
    sha256: str
    uploaded_at: datetime
    uploaded_by_name: str | None
    replaced_at: datetime | None  # the three below: when, by whom and why it was replaced
    replaced_by_name: str | None
    replaced_reason: str | None


class FieldChange(BaseModel):
    field: str
    before: str | None
    after: str | None


class CustodyEvent(BaseModel):
    """One recorded handling event of an evidence file, read from the audit log."""

    id: str
    evidence_id: str
    evidence_code: str
    case_id: str
    action: str
    actor_name: str
    investigator_id: str | None
    created_at: datetime
    result: str  # stored | opened | file_sent | failed | verified | mismatch | unavailable | updated | superseded
    reason: str | None  # why it failed, or why the file was replaced
    changes: list[FieldChange]  # what an edit changed
    sha256: str | None  # recorded at upload, or calculated by an integrity check


class CustodyOut(BaseModel):
    evidence_id: str
    evidence_code: str
    case_id: str
    last_check: CustodyEvent | None  # None: never checked
    tracked_from_upload: bool  # False: uploaded before views and downloads were recorded
    events: list[CustodyEvent]  # oldest first


class VideoEvent(BaseModel):
    """A CCTV event record linked to a video by its video_filename column."""

    record_id: str
    evidence_item_id: str  # the CCTV metadata file the row came from
    evidence_code: str
    row_index: int
    timestamp: datetime | None
    offset_seconds: float | None  # None: no offset and no recording start, so the time in the video is unknown
    event_id: str | None
    camera_id: str | None
    location: str | None
    description: str | None


class MediaLink(BaseModel):
    token: str
    expires_at: datetime


class EvidenceRecordPage(ORMModel):
    total: int
    items: list[EvidenceRecordOut]


class RecordWithSource(EvidenceRecordOut):
    evidence_code: str
    evidence_title: str
    evidence_category: str
    original_filename: str
    is_synthetic: bool


class EvidenceDecision(BaseModel):
    approve: bool
    note: str = ""


class NotificationOut(BaseModel):
    id: str
    item_id: str | None
    case_id: str | None
    message: str
    read_at: datetime | None
    created_at: datetime
