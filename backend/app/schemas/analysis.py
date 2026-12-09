from datetime import datetime
from typing import Any, Literal

from pydantic import BaseModel, Field

from app.schemas.common import ORMModel
from app.schemas.evidence import RecordWithSource
from app.schemas.statements import ClaimOut

ReviewActionType = Literal["reviewed", "accepted", "dismissed", "needs_more_evidence", "reopened"]


class CorrelationParams(BaseModel):
    exact_tolerance_minutes: int = Field(default=5, ge=0, le=180)
    approximate_tolerance_minutes: int = Field(default=20, ge=1, le=360)
    open_window_hours: int = Field(default=6, ge=1, le=72)
    location_radius_m: float = Field(default=250, ge=10, le=20_000)


class CorrelationRunOut(ORMModel):
    id: str
    case_id: str
    engine_version: str
    parameters: dict[str, Any]
    status: str
    claims_analyzed: int
    records_considered: int
    findings_count: int
    summary: dict[str, Any]
    created_at: datetime
    finished_at: datetime | None
    triggered_by_name: str | None = None


class FindingEvidenceOut(BaseModel):
    role: str
    note: str
    record: RecordWithSource


class ReviewActionOut(ORMModel):
    id: str
    action: str
    note: str | None
    created_at: datetime
    user_name: str | None = None


class FindingOut(ORMModel):
    id: str
    case_id: str
    run_id: str
    claim_id: str
    finding_code: str
    status: str
    rule_id: str
    title: str
    explanation: str
    matching_attributes: list[dict[str, Any]]
    time_difference_seconds: int | None
    confidence: str
    uncertainty: str
    limitations: list[str]
    review_status: str
    review_note: str | None
    created_at: datetime


class FindingDetail(FindingOut):
    case_number: str
    case_title: str
    case_timezone: str
    claim: ClaimOut
    statement_id: str
    statement_title: str
    statement_text: str
    statement_person: str | None
    evidence: list[FindingEvidenceOut]
    review_actions: list[ReviewActionOut]


class AnalysisOverview(BaseModel):
    run: CorrelationRunOut | None
    findings: list[FindingDetail]


class ReviewRequest(BaseModel):
    action: ReviewActionType
    note: str | None = Field(default=None, max_length=4000)
