"""Chronological case timeline built from claims (statement-derived) and records (source-recorded).

The timeline is computed on request from the current data, so it can never
drift out of sync with the claims, evidence and latest analysis run.
"""

import re
from collections import defaultdict
from datetime import timedelta

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.correlation.engine import latest_run
from app.correlation.rules import person_devices, person_phones, phone_key
from app.models import Case, Claim, EvidenceItem, EvidenceRecord, Finding, FindingEvidence, Person, Statement, VideoAppearance, VideoFaceReview, VideoJob
from app.schemas.misc import TimelineEvent, TimelineOut, TimelinePerson
from app.services.describe import RECORD_TYPE_LABELS, describe_record
from app.services.evidence import current_records, raw_value, video_links

# An "Other records" row with one of these columns is a payment. KATHAN has no category for them.
TRANSACTION_COLUMNS = ("transaction_id", "txn_id", "utr", "amount")


def _lane(r: EvidenceRecord, item: EvidenceItem) -> str:
    if item.category == "other" and any(raw_value(r, c) is not None for c in TRANSACTION_COLUMNS):
        return "transaction"
    return item.category


# "On Thursday, 10 December 2026, " or "At about 16:00 on 2026-12-10, " at the start of a claim. The time is shown
# above the title already, so the few words that fit should say what happened.
_LEADING_TIME = re.compile(
    r"^(?:(?:on|at|about|around|approximately|the|of|in|morning|afternoon|evening|night|[ap]\.?m\.?|(?:mon|tues|wednes|thurs|fri|satur|sun)day"
    r"|jan(?:uary)?|feb(?:ruary)?|mar(?:ch)?|apr(?:il)?|may|june?|july?|aug(?:ust)?|sept?(?:ember)?|oct(?:ober)?|nov(?:ember)?|dec(?:ember)?"
    r"|\d[\d:./-]*(?:st|nd|rd|th|[ap]m)?)(?:,\s*|\s+))+(?<=, )(?=\S)",
    re.IGNORECASE,
)


def _claim_title(text: str) -> str:
    m = _LEADING_TIME.match(text)
    if not m or not any(ch.isdigit() for ch in m[0]):
        return text
    return text[m.end()].upper() + text[m.end() + 1:]


def _title(r: EvidenceRecord, lane: str, names: dict[str | None, str]) -> str:
    """A few words for the label beside the event. `describe_record` gives the full text."""
    if lane == "call":
        ends = [names.get(phone_key(n)) or n or "?" for n in (r.phone_from, r.phone_to)]
        return ("Missed: " if "missed" in (r.direction or "").lower() else "") + " → ".join(ends)
    if lane == "wifi":
        return f"{(r.event or 'event').capitalize()}: {raw_value(r, 'location') or r.location_label or '?'}"
    if lane == "gps":
        where = r.location_label or raw_value(r, "location_description")
        return f"Near {where}" if where else f"Near {r.latitude:.4f}, {r.longitude:.4f}"
    if lane == "device":
        return (r.event or "event").replace("_", " ").capitalize() + (f": {r.description}" if r.description else "")
    if lane == "cctv":
        return r.description or r.event or "Observation"
    if lane == "transaction":
        amount = raw_value(r, "amount")
        text = r.description or raw_value(r, "merchant") or raw_value(r, "payee") or "Transaction"
        return f"{amount}: {text}" if amount is not None else str(text)
    return describe_record(r)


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

    persons = list(db.scalars(select(Person).where(Person.case_id == case.id).order_by(Person.created_at)))
    owned = [(p.id, person_devices(p), person_phones(p)) for p in persons]

    names: dict[str | None, str] = {n: p.name for p in persons for n in person_phones(p)}

    person_ids = {p.id for p in persons}

    def owners(r: EvidenceRecord) -> list[str]:
        """Both ends of a call count. A camera belongs to nobody, and neither does an unregistered device,
        except a sighting an investigator confirmed in Find in CCTV, which names the person it shows."""
        if r.record_type == "cctv":
            named = raw_value(r, "person_id")
            return [named] if named in person_ids else []
        device = (r.device_id or "").strip().lower()
        numbers = {phone_key(r.phone_from), phone_key(r.phone_to)} - {None}
        return [pid for pid, devices, phones in owned if device in devices or numbers & phones]

    statements = {s.id: s for s in db.scalars(select(Statement).where(Statement.case_id == case.id))}
    events: list[TimelineEvent] = []
    excluded: list[dict] = []
    for c in db.scalars(select(Claim).where(Claim.case_id == case.id, Claim.review_status != "rejected")):
        st = statements.get(c.statement_id)
        if c.time_start is None:
            excluded.append({"id": c.id, "claim_code": c.claim_code, "label": c.normalized_claim, "reason": "No time stated",
                             "person_ids": [p for p in dict.fromkeys((st.person_id if st else None, c.counterpart_person_id)) if p],
                             "statement_id": c.statement_id})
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
                title=_claim_title(c.normalized_claim),
                person_ids=[p for p in dict.fromkeys((st.person_id if st else None, c.counterpart_person_id)) if p],
                detail=f"“{c.original_sentence}” — {c.speaker}",
                source_label=f"Statement: {st.title if st else '?'}",
                source_ref={"statement_id": c.statement_id, "claim_id": c.id, "claim_code": c.claim_code, "event_type": c.event_type, "char_start": c.char_start, "char_end": c.char_end},
                finding_statuses=claim_status.get(c.id, []),
                extraction_method=c.extraction_method,
                is_synthetic=bool(st and st.is_synthetic),
            )
        )

    items = {i.id: i for i in db.scalars(select(EvidenceItem).where(EvidenceItem.case_id == case.id))}
    videos = video_links(db, case.id)
    for r in db.scalars(
        current_records(case.id).where(EvidenceRecord.timestamp.is_not(None))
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
                lane=(lane := _lane(r, item)),
                origin="source_record",
                start=r.timestamp,  # type: ignore[arg-type]
                end=None,
                precision="exact",
                time_inferred=False,
                label=describe_record(r),
                title=_title(r, lane, names),
                person_ids=owners(r),
                detail=RECORD_TYPE_LABELS.get(r.record_type, "Record"),
                source_label=f"{item.label} · {item.original_filename} · row {r.row_index}",
                source_ref=source_ref,
                finding_statuses=record_status.get(r.id, []),
                is_synthetic=item.is_synthetic,
            )
        )
    videos_without_time = _videos(db, case.id, events)
    events.sort(key=lambda e: e.start)
    return TimelineOut(
        case_id=case.id, timezone=case.timezone, persons=[TimelinePerson(id=p.id, name=p.name) for p in persons],
        events=events, excluded_without_time=excluded, videos_without_time=videos_without_time,
    )


def _videos(db: Session, case_id: str, events: list[TimelineEvent]) -> list[dict]:
    """Each current video as a span from its recording start. A video without a recording start has no clock time:
    it is listed instead, never placed at a guessed time (the upload time is not when it was filmed)."""
    missing = []
    items = db.scalars(select(EvidenceItem).where(EvidenceItem.case_id == case_id, EvidenceItem.category == "video", EvidenceItem.is_current)
                       .order_by(EvidenceItem.evidence_code))
    for item in items:
        # The people an investigator confirmed in this video (Find in CCTV). AI suggestions alone do not count.
        confirmed = list(dict.fromkeys(db.scalars(
            select(VideoFaceReview.person_id).join(VideoAppearance, VideoAppearance.id == VideoFaceReview.appearance_id)
            .where(VideoAppearance.evidence_item_id == item.id, VideoFaceReview.status == "confirmed")
        )))
        camera = " · ".join(x for x in (item.camera_id, item.camera_location) if x)
        if item.recording_started_at is None:
            missing.append({"id": item.id, "evidence_code": item.evidence_code, "label": item.title, "camera": camera or None,
                            "reason": "No recording start time", "person_ids": confirmed})
            continue
        job = db.scalar(select(VideoJob).where(VideoJob.evidence_item_id == item.id, VideoJob.kind == "analysis", VideoJob.status == "completed")
                        .order_by(VideoJob.created_at.desc()).limit(1))
        duration = (job.video_info or {}).get("duration_seconds") if job else None
        people = 0
        if job:
            people = len(list(db.scalars(select(VideoAppearance.id).where(VideoAppearance.evidence_item_id == item.id,
                                                                           VideoAppearance.category == "person"))))
        found = f" AI Video Intelligence found {people} person track{'s' if people != 1 else ''}." if job else " Not analysed by AI Video Intelligence yet."
        events.append(
            TimelineEvent(
                id=item.id,
                kind="record",
                lane="video",
                origin="video_recording",
                start=item.recording_started_at,
                end=item.recording_started_at + timedelta(seconds=float(duration)) if duration else None,
                precision="exact",
                time_inferred=False,
                label=f"{item.evidence_code} · Video recording starts{f' ({camera})' if camera else ''}"
                      + (f", {round(float(duration))} s long" if duration else "") + ".",
                title=f"{item.evidence_code}{f' · {item.camera_id}' if item.camera_id else ''}",
                person_ids=confirmed,
                detail="Video recording. The start time is the one entered when it was uploaded or edited." + found,
                source_label=f"{item.evidence_code} · {item.original_filename}",
                source_ref={"evidence_item_id": item.id, "video_item_id": item.id, "video_offset_seconds": 0},
                finding_statuses=[],
                is_synthetic=item.is_synthetic,
            )
        )
    return missing
