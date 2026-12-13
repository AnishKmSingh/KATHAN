"""Dashboard metrics — computed from the database, never generated."""

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.models import AuditLog, Case, Claim, EvidenceItem, EvidenceRecord, Statement, User
from app.schemas.misc import AuditLogOut, DashboardMetrics, DashboardOut
from app.services import access, analysis
from app.services.cases import case_stats


def build_dashboard(db: Session, user: User) -> DashboardOut:
    cases = list(db.scalars(select(Case).where(Case.id.in_(access.visible_case_ids(user)))))
    findings_by_status: dict[str, int] = {}
    contradictions_pending = 0
    pending_total = 0
    awaiting_review = 0
    for case in cases:
        _, findings = analysis.case_findings(db, case)
        pending_here = 0
        for f in findings:
            findings_by_status[f.status] = findings_by_status.get(f.status, 0) + 1
            if f.review_status == "pending":
                pending_here += 1
                if f.status == "potential_contradiction":
                    contradictions_pending += 1
        pending_total += pending_here
        if pending_here or case.status == "under_review":
            awaiting_review += 1

    active = access.visible_case_ids(user)

    def count(model, *where) -> int:  # noqa: ANN001, ANN002
        return db.scalar(select(func.count(model.id)).where(model.case_id.in_(active), *where)) or 0

    metrics = DashboardMetrics(
        total_cases=len(cases),
        active_cases=sum(1 for c in cases if c.status == "active"),
        cases_awaiting_review=awaiting_review,
        evidence_items=count(EvidenceItem),
        evidence_records=count(EvidenceRecord),
        statements_processed=count(Statement, Statement.extraction_status == "completed"),
        statements_total=count(Statement),
        claims_extracted=count(Claim, Claim.review_status != "rejected"),
        potential_contradictions_pending=contradictions_pending,
        findings_pending_review=pending_total,
    )
    recent = sorted(cases, key=lambda c: c.last_accessed_at or c.created_at, reverse=True)[:5]
    recent_cases = [
        {
            "id": c.id,
            "case_number": c.case_number,
            "title": c.title,
            "status": c.status,
            "category": c.category,
            "is_synthetic": c.is_synthetic,
            "last_accessed_at": c.last_accessed_at,
            "stats": case_stats(db, c.id).model_dump(),
        }
        for c in recent
    ]
    numbers = dict(db.execute(select(Case.id, Case.case_number)).all())
    activity = []
    for entry in db.scalars(select(AuditLog).where(access.visible_audit(user)).order_by(AuditLog.created_at.desc()).limit(12)):
        out = AuditLogOut.model_validate(entry)
        out.case_number = numbers.get(entry.case_id or "") or entry.case_number
        activity.append(out)
    return DashboardOut(
        metrics=metrics, findings_by_status=findings_by_status, recent_cases=recent_cases, recent_activity=activity
    )
