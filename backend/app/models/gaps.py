"""Evidence gaps: AI-suggested missing evidence that an investigator reviews.

A gap links to claims, evidence records, evidence files and policy requirements,
never to findings: findings are rebuilt on every correlation run, so the finding
codes a gap came from are kept only as a snapshot (`source_findings`).
"""

from datetime import datetime
from typing import Any

from datetime import date

from sqlalchemy import JSON, Date, DateTime, ForeignKey, Integer, String, Text, UniqueConstraint
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.db.base import Base, CreatedAtMixin, IdMixin, utcnow


class GapAnalysisRun(IdMixin, CreatedAtMixin, Base):
    """One AI gap analysis of a case: correlation run + policy extraction + gap generation."""

    __tablename__ = "gap_analysis_runs"
    __table_args__ = (UniqueConstraint("case_id", "run_number"),)

    case_id: Mapped[str] = mapped_column(ForeignKey("cases.id", ondelete="CASCADE"), index=True)
    run_number: Mapped[int] = mapped_column(Integer)
    correlation_run_id: Mapped[str | None] = mapped_column(ForeignKey("correlation_runs.id", ondelete="SET NULL"))
    provider: Mapped[str] = mapped_column(String(100))  # e.g. "Google Gemini (gemini-3.5-flash-lite)"
    status: Mapped[str] = mapped_column(String(20), default="running")  # running | completed | failed
    error: Mapped[str | None] = mapped_column(Text)
    statements_count: Mapped[int] = mapped_column(Integer, default=0)
    evidence_count: Mapped[int] = mapped_column(Integer, default=0)
    claims_count: Mapped[int] = mapped_column(Integer, default=0)
    findings_count: Mapped[int] = mapped_column(Integer, default=0)
    requirements_count: Mapped[int] = mapped_column(Integer, default=0)
    gaps_created: Mapped[int] = mapped_column(Integer, default=0)
    # What was dropped and why: unknown references, duplicates, downgraded policy assessments.
    validation_notes: Mapped[list[str]] = mapped_column(JSON, default=list)
    triggered_by_id: Mapped[str | None] = mapped_column(ForeignKey("users.id", ondelete="SET NULL"))
    finished_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))


class PolicyScan(IdMixin, CreatedAtMixin, Base):
    """A policy document (TXT/PDF under Other Evidence) read for requirements, once per file version."""

    __tablename__ = "policy_scans"

    evidence_item_id: Mapped[str] = mapped_column(ForeignKey("evidence_items.id", ondelete="CASCADE"), unique=True)
    case_id: Mapped[str] = mapped_column(ForeignKey("cases.id", ondelete="CASCADE"), index=True)
    analysis_run_id: Mapped[str | None] = mapped_column(ForeignKey("gap_analysis_runs.id", ondelete="SET NULL"))
    provider: Mapped[str] = mapped_column(String(100))
    is_policy: Mapped[bool] = mapped_column(default=False)
    requirement_count: Mapped[int] = mapped_column(Integer, default=0)


class PolicyRequirement(IdMixin, CreatedAtMixin, Base):
    """One requirement stated in a policy document, with the verbatim text it came from."""

    __tablename__ = "policy_requirements"

    case_id: Mapped[str] = mapped_column(ForeignKey("cases.id", ondelete="CASCADE"), index=True)
    evidence_item_id: Mapped[str] = mapped_column(ForeignKey("evidence_items.id", ondelete="CASCADE"), index=True)
    scan_id: Mapped[str] = mapped_column(ForeignKey("policy_scans.id", ondelete="CASCADE"), index=True)
    requirement_code: Mapped[str] = mapped_column(String(20))  # REQ-001, unique within the case
    requirement: Mapped[str] = mapped_column(Text)
    source_quote: Mapped[str] = mapped_column(Text)  # verbatim from the document
    section: Mapped[str | None] = mapped_column(String(255))
    applies_to: Mapped[str | None] = mapped_column(String(255))
    evidence_of_compliance: Mapped[str | None] = mapped_column(Text)  # what would show it was met


class EvidenceGap(IdMixin, CreatedAtMixin, Base):
    __tablename__ = "evidence_gaps"
    __table_args__ = (UniqueConstraint("case_id", "gap_code"),)

    case_id: Mapped[str] = mapped_column(ForeignKey("cases.id", ondelete="CASCADE"), index=True)
    gap_code: Mapped[str] = mapped_column(String(20))  # GAP-001
    title: Mapped[str] = mapped_column(String(255))
    description: Mapped[str] = mapped_column(Text, default="")
    reason: Mapped[str] = mapped_column(Text, default="")  # why the gap was identified
    # contradiction | unsupported_claim | missing_information | policy_requirement
    gap_type: Mapped[str] = mapped_column(String(30))
    # For policy gaps: possible_violation (evidence in the case shows it was not met) or
    # compliance_unverifiable (nothing shows whether it was met). Otherwise not_applicable.
    policy_assessment: Mapped[str] = mapped_column(String(30), default="not_applicable")
    priority: Mapped[str] = mapped_column(String(10))  # high | medium | low
    # ai_suggested | open | reassess | resolved | rejected
    status: Mapped[str] = mapped_column(String(20), default="ai_suggested", index=True)
    suggested_evidence: Mapped[str] = mapped_column(Text, default="")
    source: Mapped[str] = mapped_column(String(10), default="ai")  # ai | manual
    analysis_run_id: Mapped[str | None] = mapped_column(ForeignKey("gap_analysis_runs.id", ondelete="SET NULL"))
    source_findings: Mapped[list[dict[str, Any]]] = mapped_column(JSON, default=list)  # [{code, status, title}]
    created_by_id: Mapped[str | None] = mapped_column(ForeignKey("users.id", ondelete="SET NULL"))
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow, onupdate=utcnow)
    # Follow-up task generation for this gap: none | completed | failed
    task_generation_status: Mapped[str] = mapped_column(String(20), default="none", server_default="none")
    task_generation_error: Mapped[str | None] = mapped_column(Text)
    task_generation_notes: Mapped[list[str]] = mapped_column(JSON, default=list, server_default="[]")

    links: Mapped[list["GapLink"]] = relationship(back_populates="gap", cascade="all, delete-orphan")
    events: Mapped[list["GapEvent"]] = relationship(
        back_populates="gap", cascade="all, delete-orphan", order_by="GapEvent.created_at"
    )


class GapLink(IdMixin, Base):
    """What a gap refers to: exactly one of claim, evidence record, evidence file or policy requirement."""

    __tablename__ = "gap_links"

    gap_id: Mapped[str] = mapped_column(ForeignKey("evidence_gaps.id", ondelete="CASCADE"), index=True)
    claim_id: Mapped[str | None] = mapped_column(ForeignKey("claims.id", ondelete="CASCADE"), index=True)
    evidence_record_id: Mapped[str | None] = mapped_column(ForeignKey("evidence_records.id", ondelete="CASCADE"), index=True)
    evidence_item_id: Mapped[str | None] = mapped_column(ForeignKey("evidence_items.id", ondelete="CASCADE"), index=True)
    requirement_id: Mapped[str | None] = mapped_column(ForeignKey("policy_requirements.id", ondelete="CASCADE"), index=True)

    gap: Mapped[EvidenceGap] = relationship(back_populates="links")


class GapEvent(IdMixin, CreatedAtMixin, Base):
    """Append-only history of a gap. Rows are only ever added."""

    __tablename__ = "gap_events"

    gap_id: Mapped[str] = mapped_column(ForeignKey("evidence_gaps.id", ondelete="CASCADE"), index=True)
    task_id: Mapped[str | None] = mapped_column(ForeignKey("follow_up_tasks.id", ondelete="CASCADE"), index=True)
    user_id: Mapped[str | None] = mapped_column(ForeignKey("users.id", ondelete="SET NULL"))
    actor_name: Mapped[str] = mapped_column(String(200))
    action: Mapped[str] = mapped_column(String(40))  # suggested | ...
    summary: Mapped[str] = mapped_column(String(500))
    details: Mapped[dict[str, Any]] = mapped_column(JSON, default=dict)

    gap: Mapped[EvidenceGap] = relationship(back_populates="events")


class FollowUpTask(IdMixin, CreatedAtMixin, Base):
    """A next investigative step for a gap. AI-suggested tasks wait for an investigator's approval."""

    __tablename__ = "follow_up_tasks"
    __table_args__ = (UniqueConstraint("case_id", "task_code"),)

    case_id: Mapped[str] = mapped_column(ForeignKey("cases.id", ondelete="CASCADE"), index=True)
    gap_id: Mapped[str] = mapped_column(ForeignKey("evidence_gaps.id", ondelete="CASCADE"), index=True)
    task_code: Mapped[str] = mapped_column(String(20))  # TASK-001
    title: Mapped[str] = mapped_column(String(255))
    description: Mapped[str] = mapped_column(Text, default="")
    steps: Mapped[list[str]] = mapped_column(JSON, default=list)
    evidence_to_collect: Mapped[str] = mapped_column(Text, default="")
    # ai_suggested | approved | in_progress | done | rejected. Done never changes the gap.
    status: Mapped[str] = mapped_column(String(20), default="ai_suggested", index=True)
    source: Mapped[str] = mapped_column(String(10), default="ai")
    assigned_to_id: Mapped[str | None] = mapped_column(ForeignKey("users.id", ondelete="SET NULL"))
    due_date: Mapped[date | None] = mapped_column(Date)
    created_by_id: Mapped[str | None] = mapped_column(ForeignKey("users.id", ondelete="SET NULL"))
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow, onupdate=utcnow)

    claim_links: Mapped[list["TaskClaim"]] = relationship(cascade="all, delete-orphan")


class TaskClaim(IdMixin, Base):
    __tablename__ = "task_claims"

    task_id: Mapped[str] = mapped_column(ForeignKey("follow_up_tasks.id", ondelete="CASCADE"), index=True)
    claim_id: Mapped[str] = mapped_column(ForeignKey("claims.id", ondelete="CASCADE"), index=True)
