"""Deleting cases safely.

1. A solved or on-hold case can be moved to "Deleted cases" by its owner, after typing
   the Case ID, giving a reason and entering a code emailed to them. Nothing is erased yet.
2. It can be restored for at least CASE_RETENTION_DAYS days.
3. After that, the owner can erase it permanently, with a new code. Nothing is erased
   automatically. Audit entries are always kept, including who deleted the case, when and why.
"""

import logging
from datetime import datetime, timedelta

from sqlalchemy import select, update
from sqlalchemy.orm import Session

from app.core.config import get_settings
from app.core.errors import ConflictError, ForbiddenError, ValidationFailed
from app.db.base import utcnow
from app.models import AuditLog, Case, CaseMember, OtpChallenge, User
from app.schemas.cases import DELETION_REASONS, CaseDeleteConfirm
from app.services import access, audit, otp, storage
from app.services.cases import case_stats

log = logging.getLogger(__name__)

# An active or under-review case is still being worked on, so it cannot be deleted.
DELETABLE_STATUSES = {"solved", "on_hold"}


def erasable_from(case: Case) -> datetime:
    assert case.deleted_at
    return case.deleted_at + timedelta(days=get_settings().case_retention_days)


def get_owned_case(db: Session, case_id: str, user: User, lock: bool = False) -> Case:
    """The case, deleted or not, if `user` owns it. With lock=True, two requests cannot change it at once."""
    case = access.require(db, user, case_id, "owner", allow_deleted=True)
    if case.is_synthetic:
        raise ForbiddenError("The demonstration case cannot be deleted.")
    if lock:
        db.refresh(case, with_for_update=True)
    return case


def list_deleted(db: Session, user: User) -> list[Case]:
    owned = access.member_case_ids(user).where(CaseMember.role == "owner")
    return list(
        db.scalars(
            select(Case)
            .where(Case.deleted_at.is_not(None), Case.id.in_(owned))
            .order_by(Case.deleted_at.desc())
        )
    )


def _check_can_delete(case: Case) -> None:
    if case.deleted_at:
        raise ConflictError("This case is already in Deleted cases.")
    if case.status not in DELETABLE_STATUSES:
        raise ConflictError("Mark the case as solved or on hold before deleting it.")


def _check_can_erase(case: Case) -> None:
    if not case.deleted_at:
        raise ConflictError("Move the case to Deleted cases first.")
    if erasable_from(case) > utcnow():
        raise ConflictError(f"This case can be permanently deleted from {erasable_from(case):%d %b %Y}.")


def _check_typed_id(case: Case, typed: str) -> None:
    if typed.strip().upper() != case.case_number.upper():
        raise ValidationFailed("The Case ID you typed does not match this case.")


def request_delete_code(db: Session, case: Case, user: User, typed: str) -> OtpChallenge:
    _check_can_delete(case)
    _check_typed_id(case, typed)
    return otp.request_case_code(db, user, case, otp.CASE_DELETE)


def delete_case(db: Session, case: Case, user: User, data: CaseDeleteConfirm) -> None:
    _check_can_delete(case)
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
    if not case.deleted_at:
        raise ConflictError("This case is not deleted.")
    case.deleted_at = case.deleted_by_id = case.deletion_reason = case.deletion_note = None
    audit.record(
        db, action="case.restored", summary=f"Restored case {case.case_number} from Deleted cases",
        user=user, case_id=case.id, entity_type="case", entity_id=case.id,
    )
    db.commit()


def request_erase_code(db: Session, case: Case, user: User, typed: str) -> OtpChallenge:
    _check_can_erase(case)
    _check_typed_id(case, typed)
    return otp.request_case_code(db, user, case, otp.CASE_ERASE)


def erase_case(db: Session, case: Case, user: User, challenge_id: str, code: str) -> bool:
    """Permanently remove the case and its files. Returns False if some files could not be removed."""
    _check_can_erase(case)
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
