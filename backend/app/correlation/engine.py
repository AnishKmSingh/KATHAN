"""Run the correlation engine for a case and persist the results.

* Uses only non-rejected claims and timestamped evidence records of the case
  (the current version of each evidence file).
* Produces exactly one finding per claim.
* Previous runs are kept (history). Investigator review decisions are carried
  over when the same claim, rule and primary record appear again.
"""

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.correlation import ENGINE_VERSION
from app.correlation.rules import Context, evaluate
from app.core.errors import ValidationFailed
from app.db.base import utcnow
from app.models import (
    Case,
    Claim,
    CorrelationRun,
    EvidenceItem,
    EvidenceRecord,
    Finding,
    FindingEvidence,
    Location,
    Person,
    ReviewAction,
    Statement,
    User,
    VideoJob,
)
from app.schemas.analysis import CorrelationParams
from app.services import audit
from app.services.evidence import current_records


def latest_run(db: Session, case_id: str) -> CorrelationRun | None:
    return db.scalar(
        select(CorrelationRun).where(CorrelationRun.case_id == case_id).order_by(CorrelationRun.created_at.desc())
    )


def _review_key(finding: Finding) -> tuple[str, str, str | None]:
    primary = next((l.evidence_record_id for l in finding.evidence_links if l.role == "primary"), None)
    return finding.claim_id, finding.rule_id, primary


def _footage(db: Session, case_id: str) -> list:
    """Analysed CCTV videos with a known recording start: which place and time each one covers."""
    from datetime import timedelta

    out = []
    items = db.scalars(select(EvidenceItem).where(EvidenceItem.case_id == case_id, EvidenceItem.category == "video", EvidenceItem.is_current,
                                                  EvidenceItem.approval_status == "approved", EvidenceItem.recording_started_at.is_not(None)))
    for item in items:
        job = db.scalar(select(VideoJob).where(VideoJob.evidence_item_id == item.id, VideoJob.kind == "analysis", VideoJob.status == "completed")
                        .order_by(VideoJob.created_at.desc()).limit(1))
        duration = (job.video_info or {}).get("duration_seconds") if job else None
        if duration:
            out.append((item.camera_location, item.recording_started_at, item.recording_started_at + timedelta(seconds=float(duration)), item.evidence_code))
    return out


def run_correlation(db: Session, case: Case, params: CorrelationParams, user: User | None) -> CorrelationRun:
    claims = list(
        db.scalars(
            select(Claim)
            .join(Statement, Statement.id == Claim.statement_id)
            .where(Claim.case_id == case.id, Claim.review_status != "rejected")
            .order_by(Statement.created_at, Claim.sequence)
        )
    )
    if not claims:
        raise ValidationFailed("There are no claims to analyse. Extract claims from a statement first.")

    persons = {p.id: p for p in db.scalars(select(Person).where(Person.case_id == case.id))}
    statements = {s.id: s for s in db.scalars(select(Statement).where(Statement.case_id == case.id))}
    records = list(
        db.scalars(
            current_records(case.id)
            .where(EvidenceRecord.timestamp.is_not(None))
            .order_by(EvidenceRecord.timestamp)
        )
    )
    ctx = Context(
        case=case,
        params=params,
        persons=persons,
        locations=list(db.scalars(select(Location).where(Location.case_id == case.id))),
        records=records,
        items={i.id: i for i in db.scalars(select(EvidenceItem).where(EvidenceItem.case_id == case.id, EvidenceItem.is_current))},
        footage=_footage(db, case.id),
    )

    previous = latest_run(db, case.id)
    carried: dict[tuple, Finding] = {}
    if previous:
        for f in db.scalars(select(Finding).where(Finding.run_id == previous.id)):
            if f.review_status != "pending":
                carried[_review_key(f)] = f

    run = CorrelationRun(
        case_id=case.id,
        engine_version=ENGINE_VERSION,
        parameters=params.model_dump(),
        triggered_by_id=user.id if user else None,
        records_considered=len(records),
        claims_analyzed=len(claims),
    )
    db.add(run)
    db.flush()

    summary: dict[str, int] = {}
    for n, claim in enumerate(claims, start=1):
        statement = statements.get(claim.statement_id)
        speaker = persons.get(statement.person_id) if statement and statement.person_id else None
        draft = evaluate(claim, ctx, speaker)
        finding = Finding(
            case_id=case.id,
            run_id=run.id,
            claim_id=claim.id,
            finding_code=f"F-{n:03d}",
            status=draft.status,
            rule_id=draft.rule_id,
            title=draft.title,
            explanation=draft.explanation,
            matching_attributes=draft.attributes,
            time_difference_seconds=draft.time_difference_seconds,
            confidence=draft.confidence,
            uncertainty=draft.uncertainty,
            limitations=draft.limitations,
        )
        seen: set[str] = set()
        for record, role, note in draft.evidence:
            if record.id in seen:
                continue
            seen.add(record.id)
            finding.evidence_links.append(FindingEvidence(evidence_record_id=record.id, role=role, note=note))
        db.add(finding)
        db.flush()
        prior = carried.get(_review_key(finding))
        if prior:
            finding.review_status = prior.review_status
            finding.review_note = prior.review_note
            db.add(
                ReviewAction(
                    finding_id=finding.id,
                    user_id=user.id if user else None,
                    action=prior.review_status,
                    note=f"Carried over from previous analysis run ({prior.finding_code}). {prior.review_note or ''}".strip(),
                )
            )
        summary[draft.status] = summary.get(draft.status, 0) + 1

    run.findings_count = len(claims)
    run.summary = summary
    run.finished_at = utcnow()
    audit.record(
        db,
        action="analysis.executed",
        summary=(
            f"Ran correlation engine ({ENGINE_VERSION}) on {len(claims)} claims and {len(records)} records: "
            + ", ".join(f"{v} {k.replace('_', ' ')}" for k, v in sorted(summary.items()))
        ),
        user=user,
        case_id=case.id,
        entity_type="correlation_run",
        entity_id=run.id,
        details={"parameters": params.model_dump(), "summary": summary},
    )
    db.commit()
    db.refresh(run)
    return run
