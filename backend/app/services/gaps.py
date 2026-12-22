"""AI evidence gaps (stage 1: generation).

`run_gap_analysis` re-runs the deterministic correlation engine, reads requirements from
policy documents, then asks the configured LLM which evidence is missing. Every suggestion
is validated against the case and starts as "ai_suggested" for an investigator to review.
"""

from datetime import datetime

from pydantic import ValidationError
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.ai.gaps import GAPS_SCHEMA, POLICY_SCHEMA, GapDraft, is_duplicate, parse_gaps, parse_policy, quote_in_text
from app.ai.providers import ExtractionProvider, get_llm_provider, render_prompt
from app.core.config import get_settings
from app.core.errors import DomainError, ServiceUnavailable
from app.core.timeutil import get_zone
from app.correlation.engine import latest_run, run_correlation
from app.db.base import utcnow
from app.models import (
    Case,
    CaseMember,
    Claim,
    EvidenceGap,
    EvidenceItem,
    EvidenceRecord,
    Finding,
    FollowUpTask,
    GapAnalysisRun,
    GapEvent,
    GapLink,
    PolicyRequirement,
    PolicyScan,
    Statement,
    User,
)
from app.schemas.analysis import CorrelationParams
from app.schemas.cases import role_label
from app.schemas.gaps import (
    AssigneeOut,
    GapClaimOut,
    GapCounts,
    GapEventOut,
    GapItemOut,
    GapOut,
    GapRecordOut,
    GapRunOut,
    GapsOverview,
    RequirementOut,
    TaskClaimRef,
    TaskOut,
)
from app.services import access, audit
from app.services.describe import describe_record
from app.services.evidence import video_links

DOCUMENT_TYPES = {"txt", "pdf"}
TEXT_LIMIT = 20000  # text_preview keeps at most this much of a document
ALL_RECORDS_LIMIT = 250  # send every record if the case has no more than this; else only those findings use
EXCERPT = 1500  # characters of a non-policy document shown to the model
ACTIVE = ("ai_suggested", "open", "reassess")


# ---- helpers -------------------------------------------------------------------------


def _provider() -> ExtractionProvider:
    provider = get_llm_provider(get_settings())
    if provider is None:
        raise ServiceUnavailable(
            "AI gap analysis needs an AI provider. Set LLM_PROVIDER=gemini and GEMINI_API_KEY in the server's .env, "
            "then restart the backend."
        )
    return provider


def _local(dt: datetime | None, tz: str) -> str:
    return dt.astimezone(get_zone(tz)).strftime("%d %b %Y %H:%M:%S") if dt else "no time"


def _approved_items(db: Session, case_id: str) -> list[EvidenceItem]:
    return list(
        db.scalars(
            select(EvidenceItem)
            .where(EvidenceItem.case_id == case_id, EvidenceItem.is_current, EvidenceItem.approval_status == "approved")
            .order_by(EvidenceItem.evidence_code)
        )
    )


def paragraph_of(text: str, char_start: int | None) -> int | None:
    """1-based paragraph (non-empty line) of the statement in which the claim starts."""
    if char_start is None:
        return None
    return sum(1 for line in text[:char_start].split("\n")[:-1] if line.strip()) + 1


def _next_number(db: Session, column, case_id: str, prefix: str) -> int:  # noqa: ANN001
    codes = db.scalars(select(column).where(column.class_.case_id == case_id))
    numbers = [int(c[len(prefix):]) for c in codes if c.startswith(prefix) and c[len(prefix):].isdigit()]
    return max(numbers, default=0) + 1


def add_event(
    db: Session, gap: EvidenceGap, user: User | None, action: str, summary: str, details: dict | None = None, task_id: str | None = None
) -> None:
    gap.events.append(
        GapEvent(
            task_id=task_id,
            user_id=user.id if user else None,
            actor_name=user.full_name if user else "KATHAN system",
            action=action,
            summary=summary[:500],
            details=details or {},
        )
    )


def case_context(case: Case) -> str:
    persons = "\n".join(f"- {p.name}: {role_label(p.role)}" for p in case.persons)
    return (
        f"{case.case_number}: {case.title}\nCategory: {case.category}\nTimezone of all times: {case.timezone}\n"
        f"Incident date: {case.incident_date or 'not set'}\n{case.description or ''}\nPeople:\n{persons or '- none recorded'}"
    )


# ---- policy requirements -------------------------------------------------------------


def _scan_policies(db: Session, case: Case, run: GapAnalysisRun, provider: ExtractionProvider, notes: list[str]) -> None:
    """Read requirements from TXT/PDF files under Other Evidence that have not been read yet."""
    scanned = set(db.scalars(select(PolicyScan.evidence_item_id).where(PolicyScan.case_id == case.id)))
    for item in _approved_items(db, case.id):
        if item.category != "other" or item.file_type not in DOCUMENT_TYPES or item.id in scanned:
            continue
        text = (item.text_preview or "").strip()
        if not text:
            notes.append(f"{item.evidence_code}: no text could be read from the document, so it was not checked for requirements.")
            continue
        prompt = render_prompt("policy_requirements.md", title=item.title, code=item.evidence_code, text=text)
        payload = parse_policy(provider.generate_json(prompt, POLICY_SCHEMA, "policy_requirements"), provider.label)
        scan = PolicyScan(
            evidence_item_id=item.id, case_id=case.id, analysis_run_id=run.id, provider=provider.label, is_policy=payload.is_policy
        )
        db.add(scan)
        db.flush()
        n = _next_number(db, PolicyRequirement.requirement_code, case.id, "REQ-")
        kept = 0
        for req in payload.requirements if payload.is_policy else []:
            if not quote_in_text(req.source_quote, text):
                notes.append(f"{item.evidence_code}: a requirement was discarded because its quote is not in the document ('{req.source_quote[:80]}').")
                continue
            db.add(
                PolicyRequirement(
                    case_id=case.id,
                    evidence_item_id=item.id,
                    scan_id=scan.id,
                    requirement_code=f"REQ-{n:03d}",
                    requirement=req.requirement.strip(),
                    source_quote=req.source_quote.strip(),
                    section=req.section,
                    applies_to=req.applies_to,
                    evidence_of_compliance=req.evidence_of_compliance,
                )
            )
            n += 1
            kept += 1
        scan.requirement_count = kept
        if len(text) >= TEXT_LIMIT:
            notes.append(f"{item.evidence_code}: only the first {TEXT_LIMIT:,} characters of the document were read.")
        if payload.is_policy:
            audit.record(
                db,
                action="policy.requirements_extracted",
                summary=f"Read {kept} requirement(s) from policy document {item.evidence_code} '{item.title}' ({provider.label})",
                user=None,
                case_id=case.id,
                entity_type="evidence",
                entity_id=item.id,
                details={"analysis_run": run.run_number, "requirements": kept},
            )
        db.commit()  # a document read once is not sent again, even if a later step fails


def _current_requirements(db: Session, case_id: str) -> list[PolicyRequirement]:
    return list(
        db.scalars(
            select(PolicyRequirement)
            .join(EvidenceItem, EvidenceItem.id == PolicyRequirement.evidence_item_id)
            .where(PolicyRequirement.case_id == case_id, EvidenceItem.is_current, EvidenceItem.approval_status == "approved")
            .order_by(PolicyRequirement.requirement_code)
        )
    )


# ---- gap generation ------------------------------------------------------------------


class _Refs:
    """Reference codes shown to the model, and what each one resolves to."""

    def __init__(self) -> None:
        self.claims: dict[str, Claim] = {}
        self.findings: dict[str, Finding] = {}
        self.items: dict[str, EvidenceItem] = {}
        self.records: dict[str, EvidenceRecord] = {}
        self.requirements: dict[str, PolicyRequirement] = {}


def _context(db: Session, case: Case, findings: list[Finding], requirements: list[PolicyRequirement], refs: _Refs) -> dict[str, str]:
    tz = case.timezone
    statements = {s.id: s for s in db.scalars(select(Statement).where(Statement.case_id == case.id))}
    claims = list(
        db.scalars(
            select(Claim).where(Claim.case_id == case.id, Claim.review_status != "rejected").order_by(Claim.claim_code)
        )
    )
    claim_by_id = {c.id: c for c in claims}
    claim_lines = []
    for c in claims:
        refs.claims[c.claim_code.upper()] = c
        st = statements.get(c.statement_id)
        para = paragraph_of(st.text, c.char_start) if st else None
        when = f" | time: {c.time_text}" if c.time_text else ""
        claim_lines.append(
            f"{c.claim_code} | {c.speaker} | statement '{st.title if st else '?'}'"
            f"{f', para {para}' if para else ''} | {c.normalized_claim}{when}"
        )

    items = _approved_items(db, case.id)
    item_by_id = {i.id: i for i in items}
    policy_items = {r.evidence_item_id for r in requirements}
    evidence_lines = []
    for i in items:
        refs.items[i.evidence_code.upper()] = i
        period = ""
        if i.earliest_timestamp:
            period = f" | covers {_local(i.earliest_timestamp, tz)} to {_local(i.latest_timestamp, tz)}"
        camera = f" | camera {i.camera_id or ''} {i.camera_location or ''}".rstrip() if i.camera_id or i.camera_location else ""
        line = f"{i.evidence_code} | {i.category} | {i.title} | file {i.original_filename} | {i.record_count} records{period}{camera}"
        if i.source_description:
            line += f" | source: {i.source_description}"
        if i.file_type in DOCUMENT_TYPES and i.id not in policy_items and i.text_preview:
            excerpt = " ".join(i.text_preview.split())[:EXCERPT]
            line += f"\n    text excerpt: {excerpt}"
        evidence_lines.append(line)

    # Records: all of them for a small case, otherwise those the findings rely on.
    all_records = list(
        db.scalars(
            select(EvidenceRecord)
            .where(EvidenceRecord.evidence_item_id.in_(list(item_by_id)))
            .order_by(EvidenceRecord.timestamp)
        )
    ) if item_by_id else []
    if len(all_records) > ALL_RECORDS_LIMIT:
        used = {link.evidence_record_id for f in findings for link in f.evidence_links}
        shown = [r for r in all_records if r.id in used]
        record_note = f"(Showing the {len(shown)} records the findings use, out of {len(all_records)}.)\n"
    else:
        shown = all_records
        record_note = ""
    record_lines = []
    for r in shown:
        item = item_by_id[r.evidence_item_id]
        code = f"{item.evidence_code}#{r.row_index}"
        refs.records[code.upper()] = r
        record_lines.append(f"{code} | {_local(r.timestamp, tz)} | {describe_record(r)}")

    shown_by_id = {r.id: r for r in shown}
    finding_lines = []
    for f in findings:
        refs.findings[f.finding_code.upper()] = f
        claim = claim_by_id.get(f.claim_id)
        used = []
        for link in f.evidence_links:
            r = shown_by_id.get(link.evidence_record_id)
            if r is not None:
                used.append(f"{item_by_id[r.evidence_item_id].evidence_code}#{r.row_index} ({link.role})")
        finding_lines.append(
            f"{f.finding_code} | claim {claim.claim_code if claim else '?'} | {f.status} | {f.title}\n"
            f"    {' '.join(f.explanation.split())[:600]}" + (f"\n    records: {', '.join(used)}" if used else "")
        )

    requirement_lines = []
    for req in requirements:
        refs.requirements[req.requirement_code.upper()] = req
        item = item_by_id.get(req.evidence_item_id)
        extra = "".join(
            f" | {label}: {value}"
            for label, value in (
                ("section", req.section),
                ("applies to", req.applies_to),
                ("compliance shown by", req.evidence_of_compliance),
            )
            if value
        )
        requirement_lines.append(
            f"{req.requirement_code} | from {item.evidence_code if item else '?'} | {req.requirement}{extra}\n"
            f"    quote: \"{req.source_quote}\""
        )

    existing = list(db.scalars(select(EvidenceGap).where(EvidenceGap.case_id == case.id).order_by(EvidenceGap.gap_code)))
    existing_lines = [f"{g.gap_code} ({g.status}) | {g.title}" for g in existing]

    none = "(none)"
    return {
        "case_context": case_context(case),
        "claims": "\n".join(claim_lines) or none,
        "findings": "\n".join(finding_lines) or none,
        "evidence": "\n".join(evidence_lines) or none,
        "records": record_note + ("\n".join(record_lines) or none),
        "requirements": "\n".join(requirement_lines) or none,
        "existing_gaps": "\n".join(existing_lines) or none,
    }


def _resolve(draft: GapDraft, refs: _Refs) -> tuple[list[GapLink], list[dict], str | None]:
    """Links for a draft gap, the finding snapshot, and a reason to discard it (if any)."""
    unknown = [
        code
        for code, table in (
            *((c, refs.claims) for c in draft.claim_refs),
            *((c, refs.findings) for c in draft.finding_refs),
            *((c, refs.requirements) for c in draft.requirement_refs),
        )
        if code not in table
    ] + [c for c in draft.evidence_refs if c not in refs.records and c not in refs.items]
    if unknown:
        return [], [], f"it cites references that are not in this case: {', '.join(unknown)}"
    if not (draft.claim_refs or draft.finding_refs or draft.evidence_refs or draft.requirement_refs):
        return [], [], "it cites no claim, finding, evidence or requirement"
    if draft.gap_type == "policy_requirement" and not draft.requirement_refs:
        return [], [], "it is a policy gap but cites no policy requirement"

    claim_ids: list[str] = []
    for code in draft.claim_refs:
        claim_ids.append(refs.claims[code].id)
    snapshot = []
    for code in draft.finding_refs:
        f = refs.findings[code]
        snapshot.append({"code": f.finding_code, "status": f.status, "title": f.title, "claim_id": f.claim_id})
        claim_ids.append(f.claim_id)
    links = [GapLink(claim_id=cid) for cid in dict.fromkeys(claim_ids)]
    for code in draft.evidence_refs:
        if code in refs.records:
            links.append(GapLink(evidence_record_id=refs.records[code].id))
        else:
            links.append(GapLink(evidence_item_id=refs.items[code].id))
    links += [GapLink(requirement_id=refs.requirements[code].id) for code in draft.requirement_refs]
    return links, snapshot, None


def _link_key(links: list[GapLink]) -> frozenset[str]:
    return frozenset(
        f"{k}:{v}"
        for link in links
        for k, v in (
            ("claim", link.claim_id),
            ("record", link.evidence_record_id),
            ("item", link.evidence_item_id),
            ("req", link.requirement_id),
        )
        if v
    )


def _generate_gaps(db: Session, case: Case, run: GapAnalysisRun, provider: ExtractionProvider, notes: list[str]) -> int:
    corr = latest_run(db, case.id)
    findings = list(db.scalars(select(Finding).where(Finding.run_id == corr.id).order_by(Finding.finding_code))) if corr else []
    requirements = _current_requirements(db, case.id)
    refs = _Refs()
    prompt = render_prompt("gap_generation.md", **_context(db, case, findings, requirements, refs))
    run.findings_count = len(findings)
    run.requirements_count = len(requirements)
    run.claims_count = len(refs.claims)
    run.evidence_count = len(refs.items)

    payload = parse_gaps(provider.generate_json(prompt, GAPS_SCHEMA, "evidence_gaps"), provider.label)

    existing = [
        (g.title, g.gap_type, _link_key(g.links))
        for g in db.scalars(select(EvidenceGap).where(EvidenceGap.case_id == case.id))
    ]
    n = _next_number(db, EvidenceGap.gap_code, case.id, "GAP-")
    created = 0
    for draft in payload.gaps:
        links, snapshot, problem = _resolve(draft, refs)
        if problem:
            notes.append(f"Discarded '{draft.title}': {problem}.")
            continue
        assessment = draft.policy_assessment
        if draft.gap_type != "policy_requirement":
            assessment = "not_applicable"
        elif assessment == "not_applicable":
            assessment = "compliance_unverifiable"
        elif assessment == "possible_violation" and not (draft.finding_refs or draft.evidence_refs):
            assessment = "compliance_unverifiable"
            notes.append(
                f"'{draft.title}': marked 'compliance unverifiable' instead of 'possible violation', "
                "because it cites no evidence showing the requirement was not met."
            )
        key = _link_key(links)
        repeat = is_duplicate(draft.title, draft.gap_type, key, existing)
        if repeat:
            notes.append(f"Skipped '{draft.title}': it repeats the gap '{repeat}'.")
            continue
        existing.append((draft.title, draft.gap_type, key))
        gap = EvidenceGap(
            case_id=case.id,
            gap_code=f"GAP-{n:03d}",
            title=draft.title,
            description=draft.description.strip(),
            reason=draft.reason.strip(),
            gap_type=draft.gap_type,
            policy_assessment=assessment,
            priority=draft.priority,
            status="ai_suggested",
            suggested_evidence=draft.suggested_evidence.strip(),
            source="ai",
            analysis_run_id=run.id,
            source_findings=snapshot,
        )
        gap.links = links
        db.add(gap)
        db.flush()
        add_event(db, gap, None, "suggested", f"Gap suggested by {provider.label} in analysis run #{run.run_number}")
        audit.record(
            db,
            action="gap.suggested",
            summary=f"{gap.gap_code} suggested by AI (run #{run.run_number}): {gap.title}",
            user=None,
            case_id=case.id,
            entity_type="evidence_gap",
            entity_id=gap.id,
            details={"priority": gap.priority, "gap_type": gap.gap_type, "policy_assessment": assessment},
        )
        n += 1
        created += 1
    return created


def run_gap_analysis(db: Session, case: Case, user: User) -> GapAnalysisRun:
    provider = _provider()
    previous = latest_run(db, case.id)
    params = CorrelationParams(**previous.parameters) if previous else CorrelationParams()
    corr = run_correlation(db, case, params, user)  # raises if there are no claims yet

    number = (db.scalar(select(func.max(GapAnalysisRun.run_number)).where(GapAnalysisRun.case_id == case.id)) or 0) + 1
    run = GapAnalysisRun(
        case_id=case.id,
        run_number=number,
        correlation_run_id=corr.id,
        provider=provider.label,
        status="running",
        statements_count=db.scalar(select(func.count(Statement.id)).where(Statement.case_id == case.id)) or 0,
        evidence_count=0,
        claims_count=0,
        findings_count=0,
        requirements_count=0,
        gaps_created=0,
        validation_notes=[],
        triggered_by_id=user.id,
    )
    db.add(run)
    db.commit()
    run_id = run.id

    notes: list[str] = []
    try:
        _scan_policies(db, case, run, provider, notes)
        run.gaps_created = _generate_gaps(db, case, run, provider, notes)
        run.validation_notes = notes
        run.status = "completed"
        run.finished_at = utcnow()
        audit.record(
            db,
            action="gaps.analysis_completed",
            summary=f"AI gap analysis run #{number} ({provider.label}): {run.gaps_created} gap(s) suggested",
            user=user,
            case_id=case.id,
            entity_type="gap_analysis_run",
            entity_id=run.id,
            details={"correlation_run_id": corr.id, "gaps_created": run.gaps_created, "notes": notes[:50]},
        )
        db.commit()
    except (DomainError, ValidationError) as exc:
        db.rollback()
        failed = db.get(GapAnalysisRun, run_id)
        assert failed is not None
        message = exc.message if isinstance(exc, DomainError) else str(exc)
        failed.status = "failed"
        failed.error = message[:2000]
        failed.validation_notes = notes
        failed.finished_at = utcnow()
        audit.record(
            db,
            action="gaps.analysis_failed",
            summary=f"AI gap analysis run #{number} failed ({provider.label})",
            user=user,
            case_id=case.id,
            entity_type="gap_analysis_run",
            entity_id=run_id,
            details={"error": message[:500]},
        )
        db.commit()
        if isinstance(exc, DomainError):
            raise
        raise ServiceUnavailable(message) from exc
    db.refresh(run)
    return run


# ---- read --------------------------------------------------------------------------


def _requirement_out(req: PolicyRequirement, items: dict[str, EvidenceItem]) -> RequirementOut:
    out = RequirementOut.model_validate(req)
    item = items.get(req.evidence_item_id)
    if item:
        out.evidence_code, out.evidence_title = item.label, item.title
    return out


def overview(db: Session, case: Case, user: User | None = None) -> GapsOverview:
    settings = get_settings()
    provider = get_llm_provider(settings)
    runs = {r.id: r for r in db.scalars(select(GapAnalysisRun).where(GapAnalysisRun.case_id == case.id))}
    last = max(runs.values(), key=lambda r: r.run_number, default=None)
    last_out = None
    if last:
        last_out = GapRunOut.model_validate(last)
        u = db.get(User, last.triggered_by_id) if last.triggered_by_id else None
        last_out.triggered_by_name = u.full_name if u else None

    items = {i.id: i for i in db.scalars(select(EvidenceItem).where(EvidenceItem.case_id == case.id))}
    statements = {s.id: s for s in db.scalars(select(Statement).where(Statement.case_id == case.id))}
    videos = video_links(db, case.id)
    gaps = list(db.scalars(select(EvidenceGap).where(EvidenceGap.case_id == case.id)))
    order = {"reassess": 0, "ai_suggested": 1, "open": 2, "resolved": 3, "rejected": 4}
    prio = {"high": 0, "medium": 1, "low": 2}
    gaps.sort(key=lambda g: (order.get(g.status, 9), prio.get(g.priority, 9), g.gap_code))

    users = {u.id: u.full_name for u in db.scalars(select(User).join(CaseMember, CaseMember.user_id == User.id).where(CaseMember.case_id == case.id))}
    claim_codes = dict(db.execute(select(Claim.id, Claim.claim_code).where(Claim.case_id == case.id)).all())
    gap_codes = {g.id: g.gap_code for g in gaps}
    tasks_by_gap: dict[str, list[TaskOut]] = {}
    all_tasks: list[TaskOut] = []
    for t in db.scalars(select(FollowUpTask).where(FollowUpTask.case_id == case.id).order_by(FollowUpTask.task_code)):
        to = TaskOut.model_validate(t)
        to.gap_code = gap_codes.get(t.gap_id, "")
        to.assigned_to_name = users.get(t.assigned_to_id or "") or (
            (u.full_name if (u := db.get(User, t.assigned_to_id)) else None) if t.assigned_to_id else None
        )
        to.claims = [TaskClaimRef(id=l.claim_id, claim_code=claim_codes[l.claim_id]) for l in t.claim_links if l.claim_id in claim_codes]
        tasks_by_gap.setdefault(t.gap_id, []).append(to)
        all_tasks.append(to)

    out: list[GapOut] = []
    for g in gaps:
        o = GapOut.model_validate(g)
        o.tasks = tasks_by_gap.get(g.id, [])
        run = runs.get(g.analysis_run_id or "")
        o.run_number, o.provider = (run.run_number, run.provider) if run else (None, None)
        for link in g.links:
            if link.claim_id and (c := db.get(Claim, link.claim_id)):
                st = statements.get(c.statement_id)
                o.claims.append(
                    GapClaimOut(
                        id=c.id,
                        claim_code=c.claim_code,
                        speaker=c.speaker,
                        statement_id=c.statement_id,
                        statement_title=st.title if st else "",
                        paragraph=paragraph_of(st.text, c.char_start) if st else None,
                        original_sentence=c.original_sentence,
                        normalized_claim=c.normalized_claim,
                        review_status=c.review_status,
                    )
                )
            elif link.evidence_record_id and (r := db.get(EvidenceRecord, link.evidence_record_id)):
                item = items.get(r.evidence_item_id)
                v = videos.get(r.id)
                o.records.append(
                    GapRecordOut(
                        id=r.id,
                        evidence_item_id=r.evidence_item_id,
                        evidence_code=item.label if item else "?",
                        row_index=r.row_index,
                        record_type=r.record_type,
                        timestamp=r.timestamp,
                        summary=describe_record(r),
                        video_item_id=v.video.id if v else None,
                        video_offset_seconds=v.offset_seconds if v else None,
                    )
                )
            elif link.evidence_item_id and (i := items.get(link.evidence_item_id)):
                o.items.append(GapItemOut(id=i.id, evidence_code=i.label, title=i.title, category=i.category))
            elif link.requirement_id and (req := db.get(PolicyRequirement, link.requirement_id)):
                o.requirements.append(_requirement_out(req, items))
        o.claims.sort(key=lambda c: c.claim_code)
        o.records.sort(key=lambda r: (r.timestamp is None, r.timestamp or datetime.min))
        o.events = [GapEventOut.model_validate(e) for e in g.events]
        out.append(o)

    counts = GapCounts(
        awaiting_review=sum(g.status == "ai_suggested" for g in gaps),
        open=sum(g.status == "open" for g in gaps),
        reassess=sum(g.status == "reassess" for g in gaps),
        resolved=sum(g.status == "resolved" for g in gaps),
        tasks_awaiting_review=sum(t.status == "ai_suggested" for t in all_tasks),
    )
    assignees = []
    my_role = None
    if user is not None:
        my_role = access.role_in(db, case.id, user)
        assignees = [
            AssigneeOut(id=u.id, name=u.full_name, role=m.role)
            for m, u in access.list_members(db, case, user)
            if m.role in ("owner", "editor", "analyst")
        ]
    return GapsOverview(
        ai_configured=provider is not None,
        provider=provider.label if provider else None,
        last_run=last_out,
        counts=counts,
        gaps=out,
        requirements=[_requirement_out(r, items) for r in _current_requirements(db, case.id)],
        tasks=all_tasks,
        assignees=assignees,
        my_role=my_role,
    )


def active_count(db: Session, case_id: str) -> int:
    return db.scalar(
        select(func.count(EvidenceGap.id)).where(EvidenceGap.case_id == case_id, EvidenceGap.status.in_(ACTIVE))
    ) or 0

