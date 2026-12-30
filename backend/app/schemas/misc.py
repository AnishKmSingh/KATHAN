"""Schemas for dashboard, timeline, network, reports and audit endpoints."""

from datetime import datetime
from typing import Any

from pydantic import BaseModel

from app.schemas.common import ORMModel


class AuditLogOut(ORMModel):
    id: str
    case_id: str | None
    case_number: str | None = None
    user_id: str | None
    actor_name: str
    action: str
    entity_type: str | None
    entity_id: str | None
    summary: str
    details: dict[str, Any]
    created_at: datetime


class AuditPage(BaseModel):
    total: int
    items: list[AuditLogOut]


class ReportOut(ORMModel):
    id: str
    case_id: str
    case_number: str | None = None
    case_title: str | None = None
    report_code: str
    file_size: int
    sha256: str
    created_at: datetime
    generated_by_name: str | None = None


class DashboardMetrics(BaseModel):
    total_cases: int
    active_cases: int
    cases_awaiting_review: int
    evidence_items: int
    evidence_records: int
    statements_processed: int
    statements_total: int
    claims_extracted: int
    potential_contradictions_pending: int
    findings_pending_review: int


class DashboardOut(BaseModel):
    metrics: DashboardMetrics
    findings_by_status: dict[str, int]
    # Counts per case status (active, under_review, solved, archived) and how many are marked urgent.
    case_status: dict[str, int]
    urgent_cases: int
    # Evidence by kind: gps, cctv, wifi, call, device, document, audio_video (videos and recorded statements), other.
    evidence_distribution: dict[str, int]
    # Latest-analysis findings by review state: awaiting, reviewed, further_investigation.
    finding_review: dict[str, int]
    recent_cases: list[dict[str, Any]]
    # Open cases (active / under review), urgent first, for "Continue investigation".
    open_cases: list[dict[str, Any]]
    # The latest key events (cases, statements, evidence, analysis, reviews, reports, status changes).
    recent_activity: list[AuditLogOut]


class TimelineEvent(BaseModel):
    id: str
    kind: str  # claim | record
    lane: str  # statement | gps | call | wifi | device | cctv | video | transaction | other
    origin: str  # statement_claim | source_record | video_recording
    start: datetime
    end: datetime | None
    precision: str
    time_inferred: bool
    label: str
    title: str  # short form of the label
    detail: str
    source_label: str
    # Who it belongs to: a claim's speaker and the person it names; a record's owner by number or device.
    person_ids: list[str] = []
    source_ref: dict[str, Any]
    finding_statuses: list[str]
    extraction_method: str | None = None
    is_synthetic: bool = False


class TimelinePerson(BaseModel):
    id: str
    name: str


class TimelineOut(BaseModel):
    case_id: str
    timezone: str
    persons: list[TimelinePerson]
    events: list[TimelineEvent]
    excluded_without_time: list[dict[str, Any]]
    # Videos with no recording start time: they cannot be placed on the clock.
    videos_without_time: list[dict[str, Any]] = []


class NetworkNode(BaseModel):
    id: str
    type: str
    label: str
    sublabel: str | None = None
    data: dict[str, Any] = {}


class NetworkEdge(BaseModel):
    id: str
    source: str
    target: str
    label: str
    basis: str  # recorded | investigator_confirmed | system_derived | ai_suggested
    basis_detail: str
    status: str | None = None
    data: dict[str, Any] = {}  # for links that come from a finding: which one, and whether it was reviewed


class NetworkOut(BaseModel):
    nodes: list[NetworkNode]
    edges: list[NetworkEdge]
    analysed: bool = False  # False = no analysis has run, so no claim is compared with records yet


class AssistantQuestion(BaseModel):
    question: str
    conversation_id: str | None = None  # continue this saved chat; none starts a new one


class AssistantAnswer(BaseModel):
    answer: str
    # [S1], [S2]... in the answer: a video moment, claim, statement or evidence item.
    sources: list[dict[str, Any]]
    method: str  # llm:openai (...) | rules
    lookups: list[str]
    warnings: list[str] = []
    sent_to_ai: bool  # True when the lookups' text results were sent to the AI provider
    conversation_id: str
    message_id: str


class AssistantMessageOut(BaseModel):
    id: str
    role: str
    content: str
    sources: list[dict[str, Any]]
    method: str | None
    lookups: list[str]
    warnings: list[str]
    sent_to_ai: bool
    created_at: datetime


class AssistantConversationOut(BaseModel):
    id: str
    case_id: str
    title: str
    created_at: datetime
    updated_at: datetime
    messages: int | None = None


class AssistantConversationDetail(AssistantConversationOut):
    items: list[AssistantMessageOut]
