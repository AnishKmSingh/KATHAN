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
    language_source: str | None = None
    translation_status: str = "not_applicable"
    translation_reviewed: bool = False


class StatementDetail(StatementSummary):
    text: str
    mime_type: str | None
    transcription_error: str | None
    transcript_segments: list[dict[str, Any]]
    extraction_error: str | None
    claims: list[ClaimOut]
    language_name: str | None = None
    language_confidence: float | None = None
    transcribed_at: datetime | None = None
    text_reviewed_at: datetime | None = None
    text_reviewed_by: str | None = None
    translation_text: str = ""
    translation_provider: str | None = None
    translation_error: str | None = None
    translated_at: datetime | None = None
    translation_label: str | None = None  # e.g. "AI-generated translation – Pending Investigator Review"
    translation_outdated: bool = False  # the original text changed after it was translated
    translation_reviewed_at: datetime | None = None
    translation_reviewed_by: str | None = None
    processing: bool = False  # transcription or translation is running; poll the statement
    text_warning: str | None = None  # e.g. a PDF whose Indian-script text was extracted in display order


class TranslationReview(BaseModel):
    """Save a corrected English translation and/or mark it as reviewed by the investigator."""

    text: str | None = Field(default=None, max_length=200_000)
    reviewed: bool = True
    note: str | None = Field(default=None, max_length=500)


class TranslateRequest(BaseModel):
    language: str | None = Field(default=None, max_length=20)  # choose the source language; empty = the statement's
    replace_reviewed: bool = False  # confirm replacing an investigator-reviewed translation


class StatementVersionOut(ORMModel):
    id: str
    kind: str
    version: int
    text: str
    text_sha256: str
    language: str | None
    origin: str
    reviewed: bool
    source_sha256: str | None
    note: str | None
    created_at: datetime
    created_by_id: str | None
    created_by: str | None = None


class LanguageOption(BaseModel):
    code: str
    name: str


class IntegrityResult(BaseModel):
    result: str  # intact | changed | missing
    recorded_sha256: str | None
    current_sha256: str | None
    checked_at: datetime


class ExtractionResult(BaseModel):
    statement_id: str
    method: str
    method_label: str
    claims_created: int
    warnings: list[str]
    claims: list[ClaimOut]
