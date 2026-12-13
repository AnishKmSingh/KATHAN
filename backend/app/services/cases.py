"""Case, person and location management."""

from sqlalchemy import Select, func, select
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
from app.schemas.cases import CaseCreate, CaseStats, CaseUpdate, LocationIn, PersonIn, PersonUpdate
from app.services import audit


DELETED_MESSAGE = "This case has been deleted. The investigator who created it can restore it from Deleted cases."


def get_case(db: Session, case_id: str) -> Case:
    case = db.get(Case, case_id)
    if not case:
        raise NotFoundError("Case not found.")
    if case.deleted_at:
        raise NotFoundError(DELETED_MESSAGE)
    return case


def active_case_ids() -> Select[tuple[str]]:
    """For lists and totals across cases: excludes everything that belongs to a deleted case."""
    return select(Case.id).where(Case.deleted_at.is_(None))


def list_cases(db: Session, q: str | None = None, status: str | None = None) -> list[Case]:
    stmt = select(Case).where(Case.deleted_at.is_(None)).order_by(Case.updated_at.desc())
    if q:
        like = f"%{q.strip()}%"
        stmt = stmt.where(Case.title.ilike(like) | Case.case_number.ilike(like) | Case.category.ilike(like))
    if status:
        stmt = stmt.where(Case.status == status)
    return list(db.scalars(stmt))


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
        evidence_items=count(select(func.count(EvidenceItem.id)).where(EvidenceItem.case_id == case_id)),
        evidence_records=count(select(func.count(EvidenceRecord.id)).where(EvidenceRecord.case_id == case_id)),
        findings=count(findings_q),
        potential_contradictions=count(findings_q.where(Finding.status == "potential_contradiction")),
        findings_pending_review=count(findings_q.where(Finding.review_status == "pending")),
        reports=count(select(func.count(Report.id)).where(Report.case_id == case_id)),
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
        where = " in Deleted cases" if clash.deleted_at else ""
        raise ConflictError(f"A case with ID {number} already exists{where}.")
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
        raise ConflictError(f"A case with ID {number} already exists.") from exc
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
    changes = data.model_dump(exclude_unset=True)
    if "timezone" in changes and changes["timezone"]:
        _validate_timezone(changes["timezone"])
    before = {k: str(getattr(case, k)) for k in changes}
    for key, value in changes.items():
        setattr(case, key, value)
    audit.record(
        db,
        action="case.updated",
        summary=f"Updated case metadata ({', '.join(changes) or 'no changes'})",
        user=user,
        case_id=case.id,
        entity_type="case",
        entity_id=case.id,
        details={"before": before, "after": {k: str(v) for k, v in changes.items()}},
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


def get_person(db: Session, person_id: str) -> Person:
    person = db.get(Person, person_id)
    if not person:
        raise NotFoundError("Person not found.")
    get_case(db, person.case_id)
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
    db.delete(person)
    db.commit()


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
    get_case(db, location.case_id)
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
