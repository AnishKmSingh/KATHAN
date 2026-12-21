"""Dashboard metrics — computed from the database, never generated."""

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.models import AuditLog, Case, Claim, EvidenceItem, EvidenceRecord, Statement, User
from app.schemas.misc import AuditLogOut, DashboardMetrics, DashboardOut
from app.services import access, analysis
from app.services.cases import case_stats
from app.services.evidence import AUDIO_EXT

OPEN_STATUSES = ("active", "under_review")
CASE_STATUSES = ("active", "under_review", "solved", "archived")
EVIDENCE_KINDS = ("gps", "cctv", "wifi", "call", "device", "document", "audio_video", "other")

# Review decisions grouped the way the dashboard shows them.
REVIEW_GROUP = {
    "pending": "awaiting",
    "reviewed": "reviewed",
    "dismissed": "reviewed",
    "accepted": "further_investigation",
    "needs_more_evidence": "further_investigation",
}

# Audit actions worth showing on the dashboard (the full history is on the Audit log page).
KEY_ACTIONS = (
    "case.created",
    "case.status_changed",
    "case.urgency_changed",
    "case.archived",
    "case.restored",
    "case.erased",
    "statement.added",
    "evidence.uploaded",
    "analysis.executed",
    "finding.reviewed",
    "report.generated",
)


def _case_row(db: Session, c: Case, last_activity: dict) -> dict:
    return {
        "id": c.id,
        "case_number": c.case_number,
        "title": c.title,
        "status": c.status,
        "is_urgent": c.is_urgent,
        "solved_at": c.solved_at,
        "category": c.category,
        "is_synthetic": c.is_synthetic,
        "last_accessed_at": c.last_accessed_at,
        "updated_at": max(filter(None, [c.updated_at, last_activity.get(c.id)])),
        "stats": case_stats(db, c.id).model_dump(),
    }


def _evidence_distribution(db: Session, case_ids) -> dict[str, int]:  # noqa: ANN001
    out = dict.fromkeys(EVIDENCE_KINDS, 0)
    rows = db.execute(
        select(EvidenceItem.category, EvidenceItem.file_type, EvidenceItem.processing_status, func.count(EvidenceItem.id))
        .where(EvidenceItem.case_id.in_(case_ids), EvidenceItem.is_current)
        .group_by(EvidenceItem.category, EvidenceItem.file_type, EvidenceItem.processing_status)
    )
    for category, file_type, processing, n in rows:
        # Video and audio files count as audio/video; documents (PDF / text) are stored for reading, not parsed.
        if category == "video" or file_type in AUDIO_EXT:
            kind = "audio_video"
        elif processing == "stored_only":
            kind = "document"
        else:
            kind = category if category in out else "other"
        out[kind] += n
    out["audio_video"] += (
        db.scalar(
            select(func.count(Statement.id)).where(
                Statement.case_id.in_(case_ids), Statement.source_type.in_(("audio", "video"))
            )
        )
        or 0
    )
    return out


def build_dashboard(db: Session, user: User) -> DashboardOut:
    # Archived cases are only counted; everything else is about the cases still in use.
    mine = list(db.scalars(select(Case).where(Case.id.in_(access.member_case_ids(user)))))
    cases = [c for c in mine if c.status != "archived"]
    findings_by_status: dict[str, int] = {}
    finding_review = {"awaiting": 0, "reviewed": 0, "further_investigation": 0}
    contradictions_pending = 0
    pending_total = 0
    awaiting_review = 0
    for case in cases:
        _, findings = analysis.case_findings(db, case)
        pending_here = 0
        for f in findings:
            findings_by_status[f.status] = findings_by_status.get(f.status, 0) + 1
            finding_review[REVIEW_GROUP.get(f.review_status, "reviewed")] += 1
            if f.review_status == "pending":
                pending_here += 1
                if f.status == "potential_contradiction":
                    contradictions_pending += 1
        pending_total += pending_here
        if pending_here or case.status == "under_review":
            awaiting_review += 1

    active = access.unarchived_case_ids(user)

    def count(model, *where) -> int:  # noqa: ANN001, ANN002
        return db.scalar(select(func.count(model.id)).where(model.case_id.in_(active), *where)) or 0

    metrics = DashboardMetrics(
        total_cases=len(mine),
        active_cases=sum(1 for c in cases if c.status == "active"),
        cases_awaiting_review=awaiting_review,
        evidence_items=count(EvidenceItem, EvidenceItem.is_current),
        evidence_records=count(EvidenceRecord, EvidenceRecord.item.has(EvidenceItem.is_current)),
        statements_processed=count(Statement, Statement.extraction_status == "completed"),
        statements_total=count(Statement),
        claims_extracted=count(Claim, Claim.review_status != "rejected"),
        potential_contradictions_pending=contradictions_pending,
        findings_pending_review=pending_total,
    )

    last_activity = dict(
        db.execute(
            select(AuditLog.case_id, func.max(AuditLog.created_at))
            .where(AuditLog.case_id.in_([c.id for c in cases]), AuditLog.action != "evidence.viewed")  # looking is not updating
            .group_by(AuditLog.case_id)
        ).all()
    ) if cases else {}
    recent = sorted(cases, key=lambda c: c.last_accessed_at or c.created_at, reverse=True)[:5]
    open_ = sorted(
        (c for c in cases if c.status in OPEN_STATUSES),
        key=lambda c: (c.is_urgent, c.last_accessed_at or c.created_at),
        reverse=True,
    )[:4]

    numbers = {c.id: c.case_number for c in mine}
    activity = []
    for entry in db.scalars(
        select(AuditLog)
        .where(access.visible_audit(user), AuditLog.action.in_(KEY_ACTIONS))
        .order_by(AuditLog.created_at.desc())
        .limit(6)
    ):
        out = AuditLogOut.model_validate(entry)
        out.case_number = numbers.get(entry.case_id or "") or entry.case_number
        activity.append(out)

    return DashboardOut(
        metrics=metrics,
        findings_by_status=findings_by_status,
        case_status={s: sum(1 for c in mine if c.status == s) for s in CASE_STATUSES},
        urgent_cases=sum(1 for c in cases if c.is_urgent and c.status in OPEN_STATUSES),
        evidence_distribution=_evidence_distribution(db, active),
        finding_review=finding_review,
        recent_cases=[_case_row(db, c, last_activity) for c in recent],
        open_cases=[_case_row(db, c, last_activity) for c in open_],
        recent_activity=activity,
    )
