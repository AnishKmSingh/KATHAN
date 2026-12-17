from datetime import date, datetime
from typing import Any, Literal

from pydantic import BaseModel, Field

from app.schemas.common import ORMModel

EventType = Literal[
    "arrival",
    "departure",
    "presence",
    "absence",
    "device_off",
    "device_on",
    "communication",
    "no_communication",
    "other",
]
TimePrecision = Literal["exact", "approximate", "after", "before", "range", "unspecified"]


class StatementUpdate(BaseModel):
    """Fields an editor may correct. Sending null clears person_id, statement_date or reference_date."""

    title: str | None = Field(default=None, min_length=1, max_length=255)
    person_id: str | None = None
    text: str | None = Field(default=None, max_length=100_000)
    text_reviewed: bool | None = None
    statement_date: datetime | None = None  # when the statement was given / recorded
    reference_date: date | None = None  # the day the described events happened
    language: str | None = Field(default=None, max_length=20)


class ClaimOut(ORMModel):
    id: str
    case_id: str
    statement_id: str
    claim_code: str
    sequence: int
    speaker: str
    original_sentence: str
    normalized_claim: str
    subject: str
    action: str
    event_type: str
    polarity: str
    location_text: str | None
    location_id: str | None
    counterpart_person_id: str | None
    claim_date: date | None
    time_text: str | None
    time_start: datetime | None
    time_end: datetime | None
    time_precision: str
    entities: list[dict[str, Any]]
    char_start: int | None
    char_end: int | None
    is_explicit: bool
    inferred_fields: list[str]
    extraction_method: str
    extraction_confidence: float | None
    review_status: str
    reviewed_at: datetime | None
    updated_at: datetime


class ClaimUpdate(BaseModel):
    normalized_claim: str | None = Field(default=None, min_length=3, max_length=2000)
    subject: str | None = Field(default=None, min_length=1, max_length=200)
    action: str | None = None
    event_type: EventType | None = None
    polarity: Literal["affirmed", "negated"] | None = None
    location_text: str | None = None
    location_id: str | None = None
    counterpart_person_id: str | None = None
    time_text: str | None = None
    time_start: datetime | None = None
    time_end: datetime | None = None
    time_precision: TimePrecision | None = None


class ClaimReview(BaseModel):
    decision: Literal["accept", "reject", "reset"]


class StatementSummary(ORMModel):
    id: str
    case_id: str
    person_id: str | None
    person_name: str | None = None
    title: str
    source_type: str
    statement_date: datetime | None
    reference_date: date | None
    language: str | None
    original_filename: str | None
    file_size: int | None
    sha256: str | None
    text_status: str
    text_reviewed: bool
    transcription_status: str
    transcription_provider: str | None
    extraction_status: str
    extraction_method: str | None
    extracted_at: datetime | None
    is_synthetic: bool
    created_at: datetime
    claim_count: int = 0


class StatementDetail(StatementSummary):
    text: str
    mime_type: str | None
    transcription_error: str | None
    transcript_segments: list[dict[str, Any]]
    extraction_error: str | None
    claims: list[ClaimOut]


class ExtractionResult(BaseModel):
    statement_id: str
    method: str
    method_label: str
    claims_created: int
    warnings: list[str]
    claims: list[ClaimOut]
