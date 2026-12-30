"""Case, person and location management."""

from sqlalchemy import func, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.core.errors import ConflictError, NotFoundError, ValidationFailed
from app.core.timeutil import get_zone
from app.db.base import utcnow
from app.models import (
    Case,
    Claim,
    CorrelationRun,
    EvidenceItem,
    EvidenceRecord,
    Finding,
    Location,
    Person,
    Report,
    Statement,
    User,
)
from app.schemas.cases import (
    HOLD_LABELS,
    CaseCreate,
    CaseStats,
    CaseStatusChange,
    CaseUpdate,
    HoldIn,
    LocationIn,
    PersonIn,
    PersonUpdate,
    case_status_label,
)
from app.services import access, audit, gaps, passwords, storage, video_faces
from app.services.evidence import current_records


def list_cases(db: Session, user: User, q: str | None = None, status: str | None = None) -> list[Case]:
    """The user's cases. Archived ones are only included when asked for with status="archived"."""
    ids = access.member_case_ids(user) if status == "archived" else access.unarchived_case_ids(user)
    stmt = select(Case).where(Case.id.in_(ids)).order_by(Case.updated_at.desc())
    if q:
        like = f"%{q.strip()}%"
        stmt = stmt.where(Case.title.ilike(like) | Case.case_number.ilike(like) | Case.category.ilike(like))
    if status:
        stmt = stmt.where(Case.status == status)
    return list(db.scalars(stmt))


def same_title(db: Session, user: User, title: str) -> list[Case]:
    """The user's cases that already have this title, ignoring case and extra spaces."""
    def plain(value):  # noqa: ANN001, ANN202
        return func.lower(func.trim(func.regexp_replace(value, r"\s+", " ", "g")))

    stmt = select(Case).where(plain(Case.title) == plain(title), Case.id.in_(access.member_case_ids(user)))
    return list(db.scalars(stmt.order_by(Case.case_number).limit(5)))


def lock_case(db: Session, case: Case) -> Case:
    """Reload the case and lock it, so that two requests cannot change its state at once."""
    locked = db.scalar(select(Case).where(Case.id == case.id).with_for_update().execution_options(populate_existing=True))
    if locked is None:
        raise NotFoundError(access.CASE_NOT_FOUND)
    return locked


def case_stats(db: Session, case_id: str) -> CaseStats:
    def count(stmt) -> int:  # noqa: ANN001
        return db.scalar(stmt) or 0

    latest_run = db.scalar(
        select(CorrelationRun).where(CorrelationRun.case_id == case_id).order_by(CorrelationRun.created_at.desc())
    )
    findings_q = select(func.count(Finding.id)).where(Finding.case_id == case_id)
    if latest_run:
        findings_q = findings_q.where(Finding.run_id == latest_run.id)
    else:
        findings_q = findings_q.where(Finding.id.is_(None))
    return CaseStats(
        statements=count(select(func.count(Statement.id)).where(Statement.case_id == case_id)),
        claims=count(
            select(func.count(Claim.id)).where(Claim.case_id == case_id, Claim.review_status != "rejected")
        ),
        claims_pending_review=count(
            select(func.count(Claim.id)).where(Claim.case_id == case_id, Claim.review_status == "pending")
        ),
        evidence_items=count(select(func.count(EvidenceItem.id)).where(EvidenceItem.case_id == case_id, EvidenceItem.is_current)),
        evidence_records=count(select(func.count()).select_from(current_records(case_id).subquery())),
        findings=count(findings_q),
        potential_contradictions=count(findings_q.where(Finding.status == "potential_contradiction")),
        findings_pending_review=count(findings_q.where(Finding.review_status == "pending")),
        reports=count(select(func.count(Report.id)).where(Report.case_id == case_id)),
        gaps_active=gaps.active_count(db, case_id),
        last_analysis_at=latest_run.created_at if latest_run else None,
    )


def _validate_timezone(name: str) -> None:
    if get_zone(name).key != name and name != "UTC":
        raise ValidationFailed(f"Unknown timezone '{name}'.")


def create_case(db: Session, data: CaseCreate, user: User, is_synthetic: bool = False) -> Case:
    _validate_timezone(data.timezone)
    number = data.case_number.strip().upper()
    clash = db.scalar(select(Case).where(func.upper(Case.case_number) == number))
    if clash:
        mine = access.role_in(db, clash.id, user)
        where = " It is in Archived cases." if mine and clash.status == "archived" else ""
        raise ConflictError(f"The Case ID {number} is already in use. Choose another one.{where}")
    case = Case(
        case_number=number,
        title=data.title.strip(),
        description=data.description.strip(),
        category=data.category,
        incident_date=data.incident_date,
        location=data.location,
        timezone=data.timezone,
        is_synthetic=is_synthetic,
        created_by_id=user.id,
        last_accessed_at=utcnow(),
    )
    db.add(case)
    try:
        db.flush()
    except IntegrityError as exc:
        db.rollback()
        raise ConflictError(f"The Case ID {number} is already in use. Choose another one.") from exc
    access.add_owner(db, case, user)
    for p in data.persons:
        db.add(Person(case_id=case.id, **p.model_dump()))
    audit.record(
        db,
        action="case.created",
        summary=f"Created case {case.case_number} — {case.title}",
        user=user,
        case_id=case.id,
        entity_type="case",
        entity_id=case.id,
        details={"persons": [p.name for p in data.persons], "category": data.category},
    )
    db.commit()
    db.refresh(case)
    return case


def update_case(db: Session, case: Case, data: CaseUpdate, user: User) -> Case:
    changes = {k: v for k, v in data.model_dump(exclude_unset=True).items() if v != getattr(case, k)}
    if not changes:
        return case
    if "timezone" in changes and changes["timezone"]:
        _validate_timezone(changes["timezone"])
    before = {k: str(getattr(case, k)) for k in changes}
    for key, value in changes.items():
        setattr(case, key, value)
    audit.record(
        db,
        action="case.updated",
        summary=f"Updated case metadata ({', '.join(changes)})",
        user=user,
        case_id=case.id,
        entity_type="case",
        entity_id=case.id,
        details={"before": before, "after": {k: str(v) for k, v in changes.items()}},
    )
    db.commit()
    db.refresh(case)
    return case


def set_status(db: Session, case: Case, data: CaseStatusChange, user: User) -> Case:
    """Change the case status. Only an investigator does this; the analysis never changes it."""
    case = lock_case(db, case)
    if case.status == "archived":
        raise ConflictError(access.ARCHIVED_MESSAGE)
    if data.status == case.status:
        return case
    if data.status == "solved" and not data.confirm_solved:
        raise ValidationFailed(
            "Confirm that the investigation is complete before marking the case as solved. "
            "Findings and analysis results do not close a case on their own."
        )
    before = case.status
    now = utcnow()
    case.status = data.status
    case.status_changed_at = now
    case.status_changed_by_id = user.id
    case.solved_at = now if data.status == "solved" else None
    note = data.note.strip()
    audit.record(
        db,
        action="case.status_changed",
        summary=f"Changed the case status from {case_status_label(before)} to {case_status_label(data.status)}",
        user=user,
        case_id=case.id,
        entity_type="case",
        entity_id=case.id,
        details={"before": before, "after": data.status, "note": note} if note else {"before": before, "after": data.status},
    )
    db.commit()
    db.refresh(case)
    return case


def _refuse_demo(case: Case) -> None:
    if case.is_synthetic:
        raise ConflictError("The demonstration case is shared with every investigator, so this is not available for it.")


def _set_archived(db: Session, case: Case, user: User, archived: bool) -> Case:
    before, case.status = case.status, "archived" if archived else "solved"
    case.status_changed_at = utcnow()
    case.status_changed_by_id = user.id
    audit.record(
        db,
        action="case.archived" if archived else "case.restored",
        summary=f"Archived case {case.case_number}" if archived else f"Restored case {case.case_number} from the archive",
        user=user,
        case_id=case.id,
        entity_type="case",
        entity_id=case.id,
        details={"result": "success", "before": before, "after": case.status},
    )
    db.commit()
    db.refresh(case)
    return case


def archive_case(db: Session, case: Case, user: User, confirm: bool) -> Case:
    """Move a solved case out of the active cases. Nothing is removed."""
    case = lock_case(db, case)
    _refuse_demo(case)
    if case.status == "archived":
        raise ConflictError("This case is already archived.")
    if case.status != "solved":
        raise ConflictError("Only a solved case can be archived. Mark it as solved first.")
    if not confirm:
        raise ValidationFailed("Confirm that you want to archive this case.")
    return _set_archived(db, case, user, True)


def restore_case(db: Session, case: Case, user: User) -> Case:
    """Bring an archived case back as a solved case. The date it was solved does not change."""
    case = lock_case(db, case)
    if case.status != "archived":
        raise ConflictError("This case is not archived.")
    return _set_archived(db, case, user, False)


def place_hold(db: Session, case: Case, data: HoldIn, user: User) -> Case:
    """Forbid permanent deletion, whatever the status, until the owner releases the hold."""
    case = lock_case(db, case)
    _refuse_demo(case)
    if case.hold_type:
        raise ConflictError(f"{HOLD_LABELS[case.hold_type]} already in place. Release it before placing another one.")
    reason = data.reason.strip()
    if len(reason) < 3:
        raise ValidationFailed("Give a reason for the hold.")
    case.hold_type, case.hold_reason = data.type, reason
    case.hold_placed_at, case.hold_placed_by_id = utcnow(), user.id
    audit.record(
        db, action="case.hold_placed", summary=f"Placed a {HOLD_LABELS[data.type].lower()} on case {case.case_number}",
        user=user, case_id=case.id, entity_type="case", entity_id=case.id, details={"type": data.type, "reason": reason},
    )
    db.commit()
    db.refresh(case)
    return case


def release_hold(db: Session, case: Case, password: str, user: User) -> Case:
    if not case.hold_type:
        raise ConflictError("There is no hold on this case.")
    passwords.reauthenticate(db, user, password, case_id=case.id, purpose=f"release the hold on case {case.case_number}")
    case = lock_case(db, case)
    if not case.hold_type:
        raise ConflictError("There is no hold on this case.")
    audit.record(
        db, action="case.hold_released", summary=f"Released the {HOLD_LABELS[case.hold_type].lower()} on case {case.case_number}",
        user=user, case_id=case.id, entity_type="case", entity_id=case.id,
        details={"before": case.hold_type, "after": None, "reason": case.hold_reason, "confirmed_by": "account password"},
    )
    case.hold_type = case.hold_reason = case.hold_placed_at = case.hold_placed_by_id = None
    db.commit()
    db.refresh(case)
    return case


def change_case_number(db: Session, case: Case, number: str, password: str, user: User) -> Case:
    """The Case ID identifies the case everywhere, so changing it needs the owner's password."""
    _refuse_demo(case)
    if case.status == "archived":
        raise ConflictError(access.ARCHIVED_MESSAGE)
    before, number = case.case_number, number.strip().upper()
    if number == before:
        raise ValidationFailed("This is already the Case ID.")
    if db.scalar(select(Case.id).where(func.upper(Case.case_number) == number, Case.id != case.id)):
        raise ConflictError(f"The Case ID {number} is already in use. Choose another one.")
    passwords.reauthenticate(db, user, password, case_id=case.id, purpose=f"change the Case ID {before} to {number}")
    case.case_number = number
    audit.record(
        db, action="case.number_changed", summary=f"Changed the Case ID from {before} to {number}",
        user=user, case_id=case.id, entity_type="case", entity_id=case.id,
        details={"before": before, "after": number, "confirmed_by": "account password"},
    )
    try:
        db.commit()
    except IntegrityError as exc:
        db.rollback()
        raise ConflictError(f"The Case ID {number} is already in use. Choose another one.") from exc
    db.refresh(case)
    return case


def set_urgent(db: Session, case: Case, urgent: bool, user: User) -> Case:
    """Urgent is only ever set by hand by an investigator."""
    if case.is_urgent == urgent:
        return case
    case.is_urgent = urgent
    audit.record(
        db,
        action="case.urgency_changed",
        summary="Marked the case as urgent" if urgent else "Removed the urgent mark",
        user=user,
        case_id=case.id,
        entity_type="case",
        entity_id=case.id,
        details={"is_urgent": urgent},
    )
    db.commit()
    db.refresh(case)
    return case


def touch_case(db: Session, case: Case) -> None:
    """Record that the case was opened, without changing its 'updated_at' time."""
    now = utcnow()
    db.execute(
        Case.__table__.update()
        .where(Case.__table__.c.id == case.id)
        .values(last_accessed_at=now, updated_at=Case.__table__.c.updated_at)
    )
    db.commit()
    case.last_accessed_at = now


# ---- persons ---------------------------------------------------------------


def add_person(db: Session, case: Case, data: PersonIn, user: User) -> Person:
    person = Person(case_id=case.id, **data.model_dump())
    db.add(person)
    db.flush()
    audit.record(
        db,
        action="person.added",
        summary=f"Added person {person.name} ({person.role})",
        user=user,
        case_id=case.id,
        entity_type="person",
        entity_id=person.id,
    )
    db.commit()
    return person


def get_person(db: Session, person_id: str, user: User, role: str) -> Person:
    person = db.get(Person, person_id)
    if not person:
        raise NotFoundError("Person not found.")
    access.require(db, user, person.case_id, role, not_found="Person not found.")
    return person


def update_person(db: Session, person: Person, data: PersonUpdate, user: User) -> Person:
    changes = data.model_dump(exclude_unset=True)
    for key, value in changes.items():
        if isinstance(value, list):
            value = [v.strip() for v in value if v and v.strip()]
        setattr(person, key, value)
    audit.record(
        db,
        action="person.updated",
        summary=f"Updated person {person.name} ({', '.join(changes)})",
        user=user,
        case_id=person.case_id,
        entity_type="person",
        entity_id=person.id,
    )
    db.commit()
    return person


def delete_person(db: Session, person: Person, user: User) -> None:
    audit.record(
        db,
        action="person.removed",
        summary=f"Removed person {person.name}",
        user=user,
        case_id=person.case_id,
        entity_type="person",
        entity_id=person.id,
    )
    photo = person.photo_path
    face = video_faces.photo_removed(db, person, delete=False)  # its face reference (Find in CCTV) goes with the person
    db.delete(person)
    db.commit()
    for path in (photo, face):
        if path:
            storage.delete_file(path)


# ---- locations -------------------------------------------------------------


def add_location(db: Session, case: Case, data: LocationIn, user: User) -> Location:
    if data.associated_person_id:
        person = db.get(Person, data.associated_person_id)
        if not person or person.case_id != case.id:
            raise ValidationFailed("Associated person does not belong to this case.")
    location = Location(case_id=case.id, **data.model_dump())
    db.add(location)
    db.flush()
    audit.record(
        db,
        action="location.added",
        summary=f"Added reference location {location.name}",
        user=user,
        case_id=case.id,
        entity_type="location",
        entity_id=location.id,
    )
    db.commit()
    return location


def delete_location(db: Session, location_id: str, user: User) -> None:
    location = db.get(Location, location_id)
    if not location:
        raise NotFoundError("Location not found.")
    access.require(db, user, location.case_id, "editor", not_found="Location not found.")
    audit.record(
        db,
        action="location.removed",
        summary=f"Removed reference location {location.name}",
        user=user,
        case_id=location.case_id,
        entity_type="location",
        entity_id=location.id,
    )
    db.delete(location)
    db.commit()
