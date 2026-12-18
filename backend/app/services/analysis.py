"""Findings retrieval and investigator review."""

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.errors import NotFoundError
from app.correlation.engine import latest_run
from app.models import Case, Claim, EvidenceItem, EvidenceRecord, Finding, Person, ReviewAction, Statement, User
from app.schemas.analysis import (
    CorrelationRunOut,
    FindingDetail,
    FindingEvidenceOut,
    ReviewActionOut,
    ReviewRequest,
)
from app.schemas.evidence import RecordWithSource
from app.schemas.statements import ClaimOut
from app.services import access, audit

STATUS_ORDER = {"potential_contradiction": 0, "insufficient_evidence": 1, "unverifiable": 2, "consistent": 3}
ROLE_ORDER = {"primary": 0, "supporting": 1, "context": 2}
REVIEW_LABELS = {
    "reviewed": "Reviewed",
    "accepted": "Accepted for further investigation",
    "dismissed": "Dismissed",
    "needs_more_evidence": "Requires additional evidence",
    "reopened": "Reopened",
}


def record_with_source(record: EvidenceRecord, item: EvidenceItem) -> RecordWithSource:
    base = RecordWithSource.model_validate(
        {
            **{k: getattr(record, k) for k in RecordWithSource.model_fields if hasattr(record, k)},
            "evidence_code": item.evidence_code,
            "evidence_title": item.title,
            "evidence_category": item.category,
            "original_filename": item.original_filename,
            "is_synthetic": item.is_synthetic,
        }
    )
    return base


def run_out(db: Session, run) -> CorrelationRunOut:  # noqa: ANN001
    user = db.get(User, run.triggered_by_id) if run.triggered_by_id else None
    out = CorrelationRunOut.model_validate(run)
    out.triggered_by_name = user.full_name if user else None
    return out


def finding_detail(db: Session, finding: Finding) -> FindingDetail:
    case = db.get(Case, finding.case_id)
    claim = db.get(Claim, finding.claim_id)
    assert case and claim
    statement = db.get(Statement, claim.statement_id)
    person = db.get(Person, statement.person_id) if statement and statement.person_id else None
    evidence: list[FindingEvidenceOut] = []
    for link in sorted(finding.evidence_links, key=lambda l: ROLE_ORDER.get(l.role, 9)):
        record = db.get(EvidenceRecord, link.evidence_record_id)
        if record is None:
            continue
        item = db.get(EvidenceItem, record.evidence_item_id)
        assert item
        evidence.append(FindingEvidenceOut(role=link.role, note=link.note, record=record_with_source(record, item)))
    actions = []
    for a in finding.review_actions:
        u = db.get(User, a.user_id) if a.user_id else None
        out = ReviewActionOut.model_validate(a)
        out.user_name = u.full_name if u else None
        actions.append(out)
    data = {
        k: getattr(finding, k)
        for k in FindingDetail.model_fields
        if hasattr(finding, k) and k not in {"evidence", "review_actions"}
    }
    return FindingDetail(
        **data,
        case_number=case.case_number,
        case_title=case.title,
        case_timezone=case.timezone,
        claim=ClaimOut.model_validate(claim),
        statement_id=statement.id if statement else "",
        statement_title=statement.title if statement else "",
        statement_text=statement.text if statement else "",
        statement_person=person.name if person else None,
        evidence=evidence,
        review_actions=actions,
    )


def case_findings(db: Session, case: Case) -> tuple[object | None, list[Finding]]:
    run = latest_run(db, case.id)
    if not run:
        return None, []
    findings = list(db.scalars(select(Finding).where(Finding.run_id == run.id)))
    findings.sort(key=lambda f: (STATUS_ORDER.get(f.status, 9), f.finding_code))
    return run, findings


def get_finding(db: Session, finding_id: str, user: User, role: str = "viewer") -> Finding:
    finding = db.get(Finding, finding_id)
    if not finding:
        raise NotFoundError("Finding not found.")
    access.require(db, user, finding.case_id, role, not_found="Finding not found.")
    return finding


def review_finding(db: Session, finding: Finding, data: ReviewRequest, user: User) -> Finding:
    finding.review_status = "pending" if data.action == "reopened" else data.action
    finding.review_note = data.note or finding.review_note
    db.add(ReviewAction(finding_id=finding.id, user_id=user.id, action=data.action, note=data.note))
    audit.record(
        db,
        action="finding.reviewed",
        summary=f"Finding {finding.finding_code}: {REVIEW_LABELS.get(data.action, data.action)}",
        user=user,
        case_id=finding.case_id,
        entity_type="finding",
        entity_id=finding.id,
        details={"action": data.action, "note": data.note, "finding_status": finding.status},
    )
    db.commit()
    db.refresh(finding)
    return finding


def open_findings_across_cases(db: Session, user: User, review_status: str | None, status: str | None) -> list[Finding]:
    """Findings from the latest run of each of the user's cases (for the global Analysis page)."""
    out: list[Finding] = []
    for case in db.scalars(select(Case).where(Case.id.in_(access.unarchived_case_ids(user)))):
        run, findings = case_findings(db, case)
        for f in findings:
            if review_status and f.review_status != review_status:
                continue
            if status and f.status != status:
                continue
            out.append(f)
    out.sort(key=lambda f: (STATUS_ORDER.get(f.status, 9), f.created_at))
    return out
