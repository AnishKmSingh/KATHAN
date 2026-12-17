"""Chronological case timeline built from claims (statement-derived) and records (source-recorded).

The timeline is computed on request from the current data, so it can never
drift out of sync with the claims, evidence and latest analysis run.
"""

from collections import defaultdict

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.correlation.engine import latest_run
from app.models import Case, Claim, EvidenceItem, EvidenceRecord, Finding, FindingEvidence, Statement
from app.schemas.misc import TimelineEvent, TimelineOut
from app.services.describe import RECORD_TYPE_LABELS, describe_record
from app.services.evidence import video_links


def build_timeline(db: Session, case: Case) -> TimelineOut:
    run = latest_run(db, case.id)
    claim_status: dict[str, list[str]] = defaultdict(list)
    record_status: dict[str, list[str]] = defaultdict(list)
    if run:
        for f in db.scalars(select(Finding).where(Finding.run_id == run.id)):
            claim_status[f.claim_id].append(f.status)
        rows = db.execute(
            select(FindingEvidence.evidence_record_id, Finding.status, FindingEvidence.role)
            .join(Finding, Finding.id == FindingEvidence.finding_id)
            .where(Finding.run_id == run.id)
        )
        for rid, status, role in rows:
            record_status[rid].append(status if role != "context" else "context")

    statements = {s.id: s for s in db.scalars(select(Statement).where(Statement.case_id == case.id))}
    events: list[TimelineEvent] = []
    excluded: list[dict] = []
    for c in db.scalars(select(Claim).where(Claim.case_id == case.id, Claim.review_status != "rejected")):
        st = statements.get(c.statement_id)
        if c.time_start is None:
            excluded.append({"id": c.id, "claim_code": c.claim_code, "label": c.normalized_claim, "reason": "No time stated"})
            continue
        events.append(
            TimelineEvent(
                id=c.id,
                kind="claim",
                lane="statement",
                origin="statement_claim",
                start=c.time_start,
                end=c.time_end,
                precision=c.time_precision,
                time_inferred="time_start" in (c.inferred_fields or []),
                label=f"{c.claim_code} · {c.normalized_claim}",
                detail=f"“{c.original_sentence}” — {c.speaker}",
                source_label=f"Statement: {st.title if st else '?'}",
                source_ref={"statement_id": c.statement_id, "claim_id": c.id, "char_start": c.char_start, "char_end": c.char_end},
                finding_statuses=claim_status.get(c.id, []),
                extraction_method=c.extraction_method,
                is_synthetic=bool(st and st.is_synthetic),
            )
        )

    items = {i.id: i for i in db.scalars(select(EvidenceItem).where(EvidenceItem.case_id == case.id))}
    videos = video_links(db, case.id)
    for r in db.scalars(
        select(EvidenceRecord).where(EvidenceRecord.case_id == case.id, EvidenceRecord.timestamp.is_not(None))
    ):
        item = items[r.evidence_item_id]
        source_ref: dict = {"evidence_item_id": item.id, "record_id": r.id, "row_index": r.row_index}
        if link := videos.get(r.id):
            # A CCTV event whose video_filename names an uploaded video: open it at this moment.
            source_ref |= {"video_item_id": link.video.id, "video_offset_seconds": link.offset_seconds}
        events.append(
            TimelineEvent(
                id=r.id,
                kind="record",
                lane=item.category,
                origin="source_record",
                start=r.timestamp,  # type: ignore[arg-type]
                end=None,
                precision="exact",
                time_inferred=False,
                label=describe_record(r),
                detail=RECORD_TYPE_LABELS.get(r.record_type, "Record"),
                source_label=f"{item.evidence_code} · {item.original_filename} · row {r.row_index}",
                source_ref=source_ref,
                finding_statuses=record_status.get(r.id, []),
                is_synthetic=item.is_synthetic,
            )
        )
    events.sort(key=lambda e: e.start)
    return TimelineOut(case_id=case.id, timezone=case.timezone, events=events, excluded_without_time=excluded)
