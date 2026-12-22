"""Evidence gaps (stage 2): investigator review, manual gaps and AI follow-up tasks.

Rules:
* Only an investigator's action moves a gap or task out of "ai_suggested".
* A task being done never changes its gap; resolving a gap comes with reassessment (later stage).
* Every change adds a history row (gap_events) and an audit entry; nothing is overwritten.
"""

from datetime import date, datetime

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.ai.gaps import TASKS_SCHEMA, parse_tasks, similar_title, task_duplicate
from app.ai.providers import render_prompt
from app.core.errors import ConflictError, DomainError, ForbiddenError, NotFoundError, ValidationFailed
from app.core.timeutil import get_zone
from app.models import Case, Claim, EvidenceGap, EvidenceItem, EvidenceRecord, FollowUpTask, GapLink, PolicyRequirement, Statement, TaskClaim, User
from app.schemas.gaps import GapCreate, GapUpdate, ReviewRequest, TaskUpdate
from app.services import access, audit
from app.services.describe import describe_record
from app.services.gaps import _next_number, _provider, add_event, case_context, paragraph_of

ASSIGNABLE = ("owner", "editor", "analyst")
ACTIVE_TASKS = ("approved", "in_progress")


# ---- lookups -------------------------------------------------------------------------


def get_gap(db: Session, gap_id: str, user: User, role: str = "viewer") -> EvidenceGap:
    gap = db.get(EvidenceGap, gap_id)
    if not gap:
        raise NotFoundError("Gap not found.")
    access.require(db, user, gap.case_id, role, not_found="Gap not found.")
    return gap


def get_task(db: Session, task_id: str, user: User, role: str = "viewer") -> FollowUpTask:
    task = db.get(FollowUpTask, task_id)
    if not task:
        raise NotFoundError("Task not found.")
    access.require(db, user, task.case_id, role, not_found="Task not found.")
    return task


def _tasks_of(db: Session, gap: EvidenceGap) -> list[FollowUpTask]:
    return list(db.scalars(select(FollowUpTask).where(FollowUpTask.gap_id == gap.id).order_by(FollowUpTask.task_code)))


def _log(db: Session, gap: EvidenceGap, user: User, action: str, summary: str, details: dict | None = None, task: FollowUpTask | None = None) -> None:
    add_event(db, gap, user, action, summary, details, task_id=task.id if task else None)
    audit.record(
        db,
        action=f"{'task' if task else 'gap'}.{action}",
        summary=summary,
        user=user,
        case_id=gap.case_id,
        entity_type="follow_up_task" if task else "evidence_gap",
        entity_id=task.id if task else gap.id,
        details={"gap": gap.gap_code, **({"task": task.task_code} if task else {}), **(details or {})},
    )


def _changes(obj: object, values: dict) -> dict:
    """{field: {"from": old, "to": new}} for the values that differ, and apply them."""
    changed = {}
    for field, new in values.items():
        old = getattr(obj, field)
        if old != new:
            changed[field] = {"from": old.isoformat() if isinstance(old, date) else old, "to": new.isoformat() if isinstance(new, date) else new}
            setattr(obj, field, new)
    return changed


# ---- gaps ----------------------------------------------------------------------------


def create_manual_gap(db: Session, case: Case, data: GapCreate, user: User) -> EvidenceGap:
    title = " ".join(data.title.split())
    for other in db.scalars(select(EvidenceGap).where(EvidenceGap.case_id == case.id)):
        if similar_title(title, other.title) >= 0.85:
            raise ConflictError(f"{other.gap_code} already covers this: '{other.title}' ({other.status.replace('_', ' ')}).")
    claim_ids = list(dict.fromkeys(data.claim_ids))
    if claim_ids:
        found = set(
            db.scalars(select(Claim.id).where(Claim.id.in_(claim_ids), Claim.case_id == case.id, Claim.review_status != "rejected"))
        )
        if missing := [c for c in claim_ids if c not in found]:
            raise ValidationFailed(f"{len(missing)} selected claim(s) are not active claims of this case.")
    gap = EvidenceGap(
        case_id=case.id,
        gap_code=f"GAP-{_next_number(db, EvidenceGap.gap_code, case.id, 'GAP-'):03d}",
        title=title,
        description=data.description.strip(),
        reason=data.reason.strip(),
        gap_type="missing_information",
        policy_assessment="not_applicable",
        priority=data.priority,
        status="open",
        suggested_evidence=data.suggested_evidence.strip(),
        source="manual",
        source_findings=[],
        created_by_id=user.id,
    )
    gap.links = [GapLink(claim_id=c) for c in claim_ids]
    db.add(gap)
    db.flush()
    _log(db, gap, user, "added", f"{gap.gap_code} added manually by {user.full_name}", {"title": title, "claims": len(claim_ids)})
    db.commit()
    generate_tasks(db, gap, user, raise_errors=False)
    return gap


def update_gap(db: Session, gap: EvidenceGap, data: GapUpdate, user: User) -> EvidenceGap:
    if gap.status == "rejected":
        raise ConflictError("Restore the gap before editing it.")
    values = {k: (" ".join(v.split()) if k == "title" else v.strip()) if isinstance(v, str) else v for k, v in data.model_dump(exclude_unset=True).items() if v is not None}
    changed = _changes(gap, values)
    if changed:
        _log(db, gap, user, "edited", f"{gap.gap_code} edited by {user.full_name}: {', '.join(changed).replace('_', ' ')}", {"changes": changed})
        db.commit()
    return gap


def review_gap(db: Session, gap: EvidenceGap, data: ReviewRequest, user: User) -> EvidenceGap:
    note = data.note.strip()
    if data.action == "approve":
        if gap.status != "ai_suggested":
            raise ConflictError(f"Only an AI-suggested gap can be approved. {gap.gap_code} is {gap.status.replace('_', ' ')}.")
        gap.status = "open"
        _log(db, gap, user, "approved", f"{gap.gap_code} approved by {user.full_name}", {"note": note} if note else None)
        db.commit()
        generate_tasks(db, gap, user, raise_errors=False)
    elif data.action == "reject":
        if gap.status not in ("ai_suggested", "open"):
            raise ConflictError(f"{gap.gap_code} is {gap.status.replace('_', ' ')} and cannot be rejected.")
        if not note:
            raise ValidationFailed("Give a reason for rejecting the gap.")
        tasks = _tasks_of(db, gap)
        if active := [t.task_code for t in tasks if t.status in ACTIVE_TASKS]:
            raise ConflictError(f"{gap.gap_code} has tasks in progress ({', '.join(active)}). Reject or finish them first.")
        gap.status = "rejected"
        _log(db, gap, user, "rejected", f"{gap.gap_code} rejected by {user.full_name}: {note}", {"note": note})
        for t in tasks:
            if t.status == "ai_suggested":
                t.status = "rejected"
                _log(db, gap, user, "rejected", f"{t.task_code} rejected with its gap", {"note": note}, task=t)
        db.commit()
    else:  # restore
        if gap.status != "rejected":
            raise ConflictError("Only a rejected gap can be restored.")
        gap.status = "open" if gap.source == "manual" else "ai_suggested"
        _log(db, gap, user, "restored", f"{gap.gap_code} restored by {user.full_name}; it is {gap.status.replace('_', ' ')} again", {"note": note} if note else None)
        db.commit()
    db.refresh(gap)
    return gap


# ---- task generation -----------------------------------------------------------------


def _gap_text(db: Session, gap: EvidenceGap, tz: str) -> str:
    lines = [
        f"{gap.gap_code} | priority {gap.priority} | {gap.title}",
        f"Why it was identified: {gap.reason}",
        f"What is missing: {gap.description}",
    ]
    if gap.suggested_evidence:
        lines.append(f"Suggested evidence: {gap.suggested_evidence}")
    for link in gap.links:
        if link.claim_id and (c := db.get(Claim, link.claim_id)):
            st = db.get(Statement, c.statement_id)
            para = paragraph_of(st.text, c.char_start) if st else None
            lines.append(f"Linked claim {c.claim_code} ({c.speaker}{f', para {para}' if para else ''}): {c.normalized_claim}")
        elif link.evidence_record_id and (r := db.get(EvidenceRecord, link.evidence_record_id)):
            item = db.get(EvidenceItem, r.evidence_item_id)
            when = r.timestamp.astimezone(get_zone(tz)).strftime("%d %b %Y %H:%M:%S") if r.timestamp else "no time"
            lines.append(f"Linked record {item.evidence_code if item else '?'}#{r.row_index} | {when} | {describe_record(r)}")
        elif link.evidence_item_id and (i := db.get(EvidenceItem, link.evidence_item_id)):
            lines.append(f"Linked evidence file {i.evidence_code} | {i.category} | {i.title}")
        elif link.requirement_id and (q := db.get(PolicyRequirement, link.requirement_id)):
            lines.append(f"Linked policy requirement {q.requirement_code}: {q.requirement} (quote: \"{q.source_quote}\")")
    return "\n".join(lines)


def generate_tasks(db: Session, gap: EvidenceGap, user: User, raise_errors: bool = True) -> list[FollowUpTask]:
    """Ask the AI for 1-2 tasks for an open gap. On failure the gap keeps its status and the error is saved."""
    if gap.status not in ("open", "reassess"):
        raise ConflictError("Tasks are generated only for an open gap. Approve the gap first.")
    case = db.get(Case, gap.case_id)
    assert case is not None
    gap_id = gap.id
    try:
        provider = _provider()
        claims = list(db.scalars(select(Claim).where(Claim.case_id == case.id, Claim.review_status != "rejected").order_by(Claim.claim_code)))
        by_code = {c.claim_code.upper(): c for c in claims}
        all_tasks = list(db.scalars(select(FollowUpTask).where(FollowUpTask.case_id == case.id).order_by(FollowUpTask.task_code)))
        codes = {g.id: g.gap_code for g in db.scalars(select(EvidenceGap).where(EvidenceGap.case_id == case.id))}
        existing = "\n".join(f"{t.task_code} (gap {codes.get(t.gap_id, '?')}, {t.status}) | {t.title}" for t in all_tasks) or "(none)"
        prompt = render_prompt(
            "task_generation.md",
            case_context=case_context(case),
            gap=_gap_text(db, gap, case.timezone),
            claims="\n".join(f"{c.claim_code} | {c.speaker} | {c.normalized_claim}" for c in claims) or "(none)",
            existing_tasks=existing,
        )
        payload = parse_tasks(provider.generate_json(prompt, TASKS_SCHEMA, "follow_up_tasks"), provider.label)
    except DomainError as exc:
        db.rollback()
        gap = db.get(EvidenceGap, gap_id)
        gap.task_generation_status = "failed"
        gap.task_generation_error = exc.message[:2000]
        _log(db, gap, user, "tasks_failed", f"Task generation for {gap.gap_code} failed: {exc.message[:300]}")
        db.commit()
        if raise_errors:
            raise
        return []

    same_gap = [t.title for t in all_tasks if t.gap_id == gap.id]
    other_gaps = [t.title for t in all_tasks if t.gap_id != gap.id]
    notes: list[str] = []
    created: list[FollowUpTask] = []
    n = _next_number(db, FollowUpTask.task_code, case.id, "TASK-")
    for draft in payload.tasks:
        if len(created) == 2:
            notes.append(f"Skipped '{draft.title}': at most 2 tasks are added at a time.")
            continue
        if unknown := [r for r in draft.related_claim_refs if r not in by_code]:
            notes.append(f"Discarded '{draft.title}': it cites claims that are not in this case: {', '.join(unknown)}.")
            continue
        if not draft.steps:
            notes.append(f"Discarded '{draft.title}': it has no steps.")
            continue
        if repeat := task_duplicate(draft.title, same_gap, other_gaps):
            notes.append(f"Skipped '{draft.title}': it repeats the task '{repeat}'.")
            continue
        task = FollowUpTask(
            case_id=case.id,
            gap_id=gap.id,
            task_code=f"TASK-{n:03d}",
            title=draft.title,
            description=draft.description.strip(),
            steps=draft.steps,
            evidence_to_collect=draft.evidence_to_collect.strip(),
            status="ai_suggested",
            source="ai",
        )
        task.claim_links = [TaskClaim(claim_id=by_code[r].id) for r in draft.related_claim_refs]
        db.add(task)
        db.flush()
        _log(db, gap, user, "suggested", f"{task.task_code} suggested by {provider.label}: {task.title}", task=task)
        same_gap.append(task.title)
        created.append(task)
        n += 1
    gap.task_generation_status = "completed"
    gap.task_generation_error = None
    gap.task_generation_notes = notes
    if not created:
        _log(db, gap, user, "tasks_none", f"No new tasks for {gap.gap_code}: {provider.label} suggested none that were new", {"notes": notes})
    db.commit()
    return created


# ---- tasks ---------------------------------------------------------------------------


def review_task(db: Session, task: FollowUpTask, data: ReviewRequest, user: User) -> FollowUpTask:
    gap = db.get(EvidenceGap, task.gap_id)
    assert gap is not None
    note = data.note.strip()
    if data.action == "approve":
        if task.status != "ai_suggested":
            raise ConflictError(f"Only an AI-suggested task can be approved. {task.task_code} is {task.status.replace('_', ' ')}.")
        if gap.status not in ("open", "reassess"):
            raise ConflictError(f"Approve {gap.gap_code} before its tasks.")
        task.status = "approved"
        _log(db, gap, user, "approved", f"{task.task_code} approved by {user.full_name}", {"note": note} if note else None, task=task)
    elif data.action == "reject":
        if task.status not in ("ai_suggested", "approved"):
            raise ConflictError(f"{task.task_code} is {task.status.replace('_', ' ')} and cannot be rejected.")
        if not note:
            raise ValidationFailed("Give a reason for rejecting the task.")
        task.status = "rejected"
        _log(db, gap, user, "rejected", f"{task.task_code} rejected by {user.full_name}: {note}", {"note": note}, task=task)
    else:
        if task.status != "rejected":
            raise ConflictError("Only a rejected task can be restored.")
        if gap.status == "rejected":
            raise ConflictError(f"Restore {gap.gap_code} first.")
        task.status = "ai_suggested"
        _log(db, gap, user, "restored", f"{task.task_code} restored by {user.full_name}", {"note": note} if note else None, task=task)
    db.commit()
    db.refresh(task)
    return task


def update_task(db: Session, task: FollowUpTask, data: TaskUpdate, user: User) -> FollowUpTask:
    gap = db.get(EvidenceGap, task.gap_id)
    case = db.get(Case, task.case_id)
    assert gap is not None and case is not None
    if task.status == "rejected":
        raise ConflictError("Restore the task before changing it.")
    fields = data.model_dump(exclude_unset=True)
    planning = {k for k in ("assigned_to_id", "due_date", "status") if k in fields}
    if planning and task.status == "ai_suggested":
        raise ConflictError(f"Approve {task.task_code} before assigning it or changing its status.")

    values: dict = {}
    for k in ("title", "description", "evidence_to_collect"):
        if fields.get(k) is not None:
            values[k] = " ".join(fields[k].split()) if k == "title" else fields[k].strip()
    if fields.get("steps") is not None:
        steps = [" ".join(s.split()) for s in fields["steps"] if s.strip()]
        if not steps:
            raise ValidationFailed("A task needs at least one step.")
        values["steps"] = steps
    if "assigned_to_id" in fields:
        uid = fields["assigned_to_id"]
        if uid:
            assignee = db.get(User, uid)
            if assignee is None or access.role_in(db, case.id, assignee) not in ASSIGNABLE:
                raise ForbiddenError("Tasks can be assigned only to the owner, an editor or an analyst of this case.")
        values["assigned_to_id"] = uid
    if "due_date" in fields:
        due = fields["due_date"]
        today = datetime.now(get_zone(case.timezone)).date()
        if due is not None and due < today and due != task.due_date:
            raise ValidationFailed("The due date cannot be in the past.")
        values["due_date"] = due
    if fields.get("status") is not None:
        values["status"] = fields["status"]

    changed = _changes(task, values)
    if not changed:
        return task
    summary = []
    if "assigned_to_id" in changed:
        u = db.get(User, task.assigned_to_id) if task.assigned_to_id else None
        summary.append(f"assigned to {u.full_name}" if u else "unassigned")
        changed["assigned_to_id"]["to_name"] = u.full_name if u else None
    if "due_date" in changed:
        summary.append(f"due {task.due_date:%d %b %Y}" if task.due_date else "due date cleared")
    if "status" in changed:
        summary.append(f"status {task.status.replace('_', ' ')}")
    if edited := [k for k in changed if k in ("title", "description", "steps", "evidence_to_collect")]:
        summary.append(f"edited {', '.join(edited).replace('_', ' ')}")
    _log(db, gap, user, "updated", f"{task.task_code} {'; '.join(summary)} by {user.full_name}", {"changes": changed}, task=task)
    # A done task never changes its gap: resolving a gap needs new evidence and an investigator's decision.
    db.commit()
    db.refresh(task)
    return task
