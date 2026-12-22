from datetime import date, datetime
from typing import Any, Literal

from pydantic import BaseModel, Field

from app.schemas.common import ORMModel


class GapRunOut(ORMModel):
    id: str
    run_number: int
    provider: str
    status: str
    error: str | None
    statements_count: int
    evidence_count: int
    claims_count: int
    findings_count: int
    requirements_count: int
    gaps_created: int
    validation_notes: list[str]
    created_at: datetime
    finished_at: datetime | None
    triggered_by_name: str | None = None


class RequirementOut(ORMModel):
    id: str
    requirement_code: str
    requirement: str
    source_quote: str
    section: str | None
    applies_to: str | None
    evidence_of_compliance: str | None
    evidence_item_id: str
    evidence_code: str = ""
    evidence_title: str = ""


class GapClaimOut(BaseModel):
    id: str
    claim_code: str
    speaker: str
    statement_id: str
    statement_title: str
    paragraph: int | None
    original_sentence: str
    normalized_claim: str
    review_status: str


class GapRecordOut(BaseModel):
    id: str
    evidence_item_id: str
    evidence_code: str
    row_index: int
    record_type: str
    timestamp: datetime | None
    summary: str
    video_item_id: str | None = None  # CCTV record linked to a video: "View clip"
    video_offset_seconds: float | None = None


class GapItemOut(BaseModel):
    id: str
    evidence_code: str
    title: str
    category: str


class GapEventOut(ORMModel):
    id: str
    action: str
    summary: str
    actor_name: str
    details: dict[str, Any]
    created_at: datetime


class TaskClaimRef(BaseModel):
    id: str
    claim_code: str


class TaskOut(ORMModel):
    id: str
    task_code: str
    gap_id: str
    gap_code: str = ""
    title: str
    description: str
    steps: list[str]
    evidence_to_collect: str
    status: str
    source: str
    assigned_to_id: str | None
    assigned_to_name: str | None = None
    due_date: date | None
    claims: list[TaskClaimRef] = []
    created_at: datetime
    updated_at: datetime


class AssigneeOut(BaseModel):
    id: str
    name: str
    role: str


class GapOut(ORMModel):
    id: str
    gap_code: str
    title: str
    description: str
    reason: str
    gap_type: str
    policy_assessment: str
    priority: str
    status: str
    suggested_evidence: str
    source: str
    source_findings: list[dict[str, Any]]
    created_at: datetime
    updated_at: datetime
    run_number: int | None = None
    provider: str | None = None
    claims: list[GapClaimOut] = []
    records: list[GapRecordOut] = []
    items: list[GapItemOut] = []
    requirements: list[RequirementOut] = []
    events: list[GapEventOut] = []
    task_generation_status: str
    task_generation_error: str | None
    task_generation_notes: list[str]
    tasks: list[TaskOut] = []


class GapCounts(BaseModel):
    awaiting_review: int = 0
    open: int = 0
    reassess: int = 0
    resolved: int = 0
    tasks_awaiting_review: int = 0


class GapsOverview(BaseModel):
    ai_configured: bool
    provider: str | None
    last_run: GapRunOut | None
    counts: GapCounts
    gaps: list[GapOut]
    requirements: list[RequirementOut]
    tasks: list[TaskOut] = []
    assignees: list[AssigneeOut] = []
    my_role: str | None = None


Priority = Literal["high", "medium", "low"]


class GapCreate(BaseModel):
    title: str = Field(min_length=3, max_length=255)
    description: str = Field(min_length=1, max_length=5000)
    reason: str = Field(min_length=1, max_length=5000)
    priority: Priority
    suggested_evidence: str = Field(default="", max_length=5000)
    claim_ids: list[str] = Field(default=[], max_length=50)


class GapUpdate(BaseModel):
    title: str | None = Field(default=None, min_length=3, max_length=255)
    description: str | None = Field(default=None, max_length=5000)
    reason: str | None = Field(default=None, max_length=5000)
    priority: Priority | None = None
    suggested_evidence: str | None = Field(default=None, max_length=5000)


class ReviewRequest(BaseModel):
    action: Literal["approve", "reject", "restore"]
    note: str = Field(default="", max_length=1000)


class TaskUpdate(BaseModel):
    title: str | None = Field(default=None, min_length=3, max_length=255)
    description: str | None = Field(default=None, max_length=5000)
    steps: list[str] | None = Field(default=None, max_length=12)
    evidence_to_collect: str | None = Field(default=None, max_length=5000)
    assigned_to_id: str | None = None
    due_date: date | None = None
    status: Literal["approved", "in_progress", "done"] | None = None
