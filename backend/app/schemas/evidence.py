from datetime import datetime
from typing import Any, Literal

from app.schemas.common import ORMModel

EvidenceCategory = Literal["gps", "call", "wifi", "device", "cctv", "other"]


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


class EvidenceItemDetail(EvidenceItemOut):
    text_preview: str | None


class EvidenceRecordPage(ORMModel):
    total: int
    items: list[EvidenceRecordOut]


class RecordWithSource(EvidenceRecordOut):
    evidence_code: str
    evidence_title: str
    evidence_category: str
    original_filename: str
    is_synthetic: bool
