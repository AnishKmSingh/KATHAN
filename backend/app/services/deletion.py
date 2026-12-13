"""Deleting cases safely.

1. A closed case can be moved to "Deleted cases" by the investigator who created it, after typing
   the Case ID, giving a reason and entering a code emailed to them. Nothing is erased yet.
2. It can be restored for at least CASE_RETENTION_DAYS days.
3. After that, the same investigator can erase it permanently, with a new code. Nothing is erased
   automatically. Audit entries are always kept, including who deleted the case, when and why.
"""

import logging
from datetime import datetime, timedelta

from sqlalchemy import select, update
from sqlalchemy.orm import Session

from app.core.config import get_settings
from app.core.errors import ConflictError, ForbiddenError, NotFoundError, ValidationFailed
from app.db.base import utcnow
from app.models import AuditLog, Case, OtpChallenge, User
from app.schemas.cases import DELETION_REASONS, CaseDeleteConfirm
from app.services import audit, otp, storage
from app.services.cases import case_stats

log = logging.getLogger(__name__)


def is_owner(case: Case, user: User) -> bool:
    """Only the creator may delete a case. The synthetic demonstration case is protected."""
    return not case.is_synthetic and case.created_by_id == user.id


def erasable_from(case: Case) -> datetime:
    assert case.deleted_at
    return case.deleted_at + timedelta(days=get_settings().case_retention_days)


def get_case_any(db: Session, case_id: str, lock: bool = False) -> Case:
    """Unlike cases.get_case, this also returns deleted cases. With lock=True, two requests cannot change it at once."""
    stmt = select(Case).where(Case.id == case_id)
    case = db.scalar(stmt.with_for_update() if lock else stmt)
    if not case:
        raise NotFoundError("Case not found.")
    return case


def list_deleted(db: Session, user: User) -> list[Case]:
    return list(
        db.scalars(
            select(Case)
            .where(Case.deleted_at.is_not(None), Case.created_by_id == user.id)
            .order_by(Case.deleted_at.desc())
        )
    )


def _check_owner(case: Case, user: User) -> None:
    if case.is_synthetic:
        raise ForbiddenError("The demonstration case cannot be deleted.")
    if not is_owner(case, user):
        raise ForbiddenError("Only the investigator who created this case can delete or restore it.")


def _check_can_delete(case: Case, user: User) -> None:
    _check_owner(case, user)
    if case.deleted_at:
        raise ConflictError("This case is already in Deleted cases.")
    if case.status != "closed":
        raise ConflictError("Close the case before deleting it.")


def _check_can_erase(case: Case, user: User) -> None:
    _check_owner(case, user)
    if not case.deleted_at:
        raise ConflictError("Move the case to Deleted cases first.")
    if erasable_from(case) > utcnow():
        raise ConflictError(f"This case can be permanently deleted from {erasable_from(case):%d %b %Y}.")


def _check_typed_id(case: Case, typed: str) -> None:
    if typed.strip().upper() != case.case_number.upper():
        raise ValidationFailed("The Case ID you typed does not match this case.")


def request_delete_code(db: Session, case: Case, user: User, typed: str) -> OtpChallenge:
    _check_can_delete(case, user)
    _check_typed_id(case, typed)
    return otp.request_case_code(db, user, case, otp.CASE_DELETE)


def delete_case(db: Session, case: Case, user: User, data: CaseDeleteConfirm) -> None:
    _check_can_delete(case, user)
    otp.verify_case_code(db, data.challenge_id, data.code, user, case, otp.CASE_DELETE)
    case.deleted_at = utcnow()
    case.deleted_by_id = user.id
    case.deletion_reason = data.reason
    case.deletion_note = data.note.strip() or None
    audit.record(
        db,
        action="case.deleted",
        summary=f"Moved case {case.case_number} to Deleted cases. Reason: {DELETION_REASONS[data.reason]}",
        user=user,
        case_id=case.id,
        entity_type="case",
        entity_id=case.id,
        details={"reason": data.reason, "note": case.deletion_note, "confirmed_by": "email code", "contents": _contents(db, case)},
    )
    db.commit()


def restore_case(db: Session, case: Case, user: User) -> None:
    _check_owner(case, user)
    if not case.deleted_at:
        raise ConflictError("This case is not deleted.")
    case.deleted_at = case.deleted_by_id = case.deletion_reason = case.deletion_note = None
    audit.record(
        db, action="case.restored", summary=f"Restored case {case.case_number} from Deleted cases",
        user=user, case_id=case.id, entity_type="case", entity_id=case.id,
    )
    db.commit()


def request_erase_code(db: Session, case: Case, user: User, typed: str) -> OtpChallenge:
    _check_can_erase(case, user)
    _check_typed_id(case, typed)
    return otp.request_case_code(db, user, case, otp.CASE_ERASE)


def erase_case(db: Session, case: Case, user: User, challenge_id: str, code: str) -> bool:
    """Permanently remove the case and its files. Returns False if some files could not be removed."""
    _check_can_erase(case, user)
    otp.verify_case_code(db, challenge_id, code, user, case, otp.CASE_ERASE)
    case_id, number = case.id, case.case_number
    reason = case.deletion_reason or ""
    audit.record(
        db,
        action="case.erased",
        summary=f"Permanently deleted case {number}. Reason: {DELETION_REASONS.get(reason, 'not given')}",
        user=user,
        case_id=case_id,
        entity_type="case",
        entity_id=case_id,
        details={
            "reason": reason,
            "note": case.deletion_note,
            "moved_to_deleted_at": case.deleted_at.isoformat() if case.deleted_at else None,
            "confirmed_by": "email code",
            "contents": _contents(db, case),
        },
    )
    db.flush()
    # The case row is about to go, so its audit entries need their own copy of the Case ID.
    db.execute(update(AuditLog).where(AuditLog.case_id == case_id).values(case_number=number))
    db.delete(case)
    db.commit()
    # Files go last: if the database step fails, no evidence has been lost.
    try:
        storage.delete_case_files(case_id)
    except OSError:
        log.exception("Case %s was erased but some stored files could not be removed.", case_id)
        return False
    return True


def _contents(db: Session, case: Case) -> dict[str, int]:
    s = case_stats(db, case.id)
    return {"statements": s.statements, "claims": s.claims, "evidence_items": s.evidence_items, "reports": s.reports}
