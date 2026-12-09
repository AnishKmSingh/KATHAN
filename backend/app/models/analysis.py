from datetime import datetime
from typing import Any

from sqlalchemy import JSON, DateTime, ForeignKey, Integer, String, Text
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.db.base import Base, CreatedAtMixin, IdMixin


class CorrelationRun(IdMixin, CreatedAtMixin, Base):
    """One execution of the deterministic correlation engine for a case."""

    __tablename__ = "correlation_runs"

    case_id: Mapped[str] = mapped_column(ForeignKey("cases.id", ondelete="CASCADE"), index=True)
    engine_version: Mapped[str] = mapped_column(String(30))
    parameters: Mapped[dict[str, Any]] = mapped_column(JSON, default=dict)
    status: Mapped[str] = mapped_column(String(20), default="completed")  # completed | failed
    claims_analyzed: Mapped[int] = mapped_column(Integer, default=0)
    records_considered: Mapped[int] = mapped_column(Integer, default=0)
    findings_count: Mapped[int] = mapped_column(Integer, default=0)
    summary: Mapped[dict[str, Any]] = mapped_column(JSON, default=dict)
    finished_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    triggered_by_id: Mapped[str | None] = mapped_column(ForeignKey("users.id", ondelete="SET NULL"))


class Finding(IdMixin, CreatedAtMixin, Base):
    """An explainable result linking one claim to zero or more evidence records."""

    __tablename__ = "findings"

    case_id: Mapped[str] = mapped_column(ForeignKey("cases.id", ondelete="CASCADE"), index=True)
    run_id: Mapped[str] = mapped_column(ForeignKey("correlation_runs.id", ondelete="CASCADE"), index=True)
    claim_id: Mapped[str] = mapped_column(ForeignKey("claims.id", ondelete="CASCADE"), index=True)
    finding_code: Mapped[str] = mapped_column(String(20))  # e.g. F-001
    # consistent | potential_contradiction | insufficient_evidence | unverifiable
    status: Mapped[str] = mapped_column(String(30), index=True)
    rule_id: Mapped[str] = mapped_column(String(60))
    title: Mapped[str] = mapped_column(String(255))
    explanation: Mapped[str] = mapped_column(Text)
    matching_attributes: Mapped[list[dict[str, Any]]] = mapped_column(JSON, default=list)
    time_difference_seconds: Mapped[int | None] = mapped_column(Integer)
    confidence: Mapped[str] = mapped_column(String(10), default="low")  # low | medium | high
    uncertainty: Mapped[str] = mapped_column(Text, default="")
    limitations: Mapped[list[str]] = mapped_column(JSON, default=list)

    # pending | reviewed | accepted | dismissed | needs_more_evidence
    review_status: Mapped[str] = mapped_column(String(30), default="pending", index=True)
    review_note: Mapped[str | None] = mapped_column(Text)

    evidence_links: Mapped[list["FindingEvidence"]] = relationship(
        back_populates="finding", cascade="all, delete-orphan"
    )
    review_actions: Mapped[list["ReviewAction"]] = relationship(
        back_populates="finding", cascade="all, delete-orphan", order_by="ReviewAction.created_at"
    )


class FindingEvidence(IdMixin, Base):
    """Which evidence record a finding relies on, and in what role."""

    __tablename__ = "finding_evidence"

    finding_id: Mapped[str] = mapped_column(ForeignKey("findings.id", ondelete="CASCADE"), index=True)
    evidence_record_id: Mapped[str] = mapped_column(ForeignKey("evidence_records.id", ondelete="CASCADE"), index=True)
    role: Mapped[str] = mapped_column(String(20))  # primary | supporting | context
    note: Mapped[str] = mapped_column(Text, default="")

    finding: Mapped[Finding] = relationship(back_populates="evidence_links")


class ReviewAction(IdMixin, CreatedAtMixin, Base):
    """An investigator decision on a finding (kept as an append-only history)."""

    __tablename__ = "review_actions"

    finding_id: Mapped[str] = mapped_column(ForeignKey("findings.id", ondelete="CASCADE"), index=True)
    user_id: Mapped[str | None] = mapped_column(ForeignKey("users.id", ondelete="SET NULL"))
    action: Mapped[str] = mapped_column(String(30))
    note: Mapped[str | None] = mapped_column(Text)

    finding: Mapped[Finding] = relationship(back_populates="review_actions")
