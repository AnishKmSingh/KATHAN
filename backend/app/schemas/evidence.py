from datetime import datetime
from typing import Any, Literal

from pydantic import BaseModel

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
    is_synthetic: bool
    created_at: datetime
    uploaded_by_name: str | None = None
    camera_id: str | None = None
    camera_location: str | None = None
    recording_started_at: datetime | None = None


class EvidenceItemDetail(EvidenceItemOut):
    text_preview: str | None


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
    result: str  # stored | opened | file_sent | failed | verified | mismatch | unavailable
    reason: str | None  # why it failed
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
