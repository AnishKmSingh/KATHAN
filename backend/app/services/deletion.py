"""Permanent deletion of a case. Archiving (services/cases.py) is the normal way to put a case away.

A case is only deleted after three separate steps, all decided on the server:
1. every rule allows it: solved or archived, owner, no hold, retention period over (`blockers`);
2. the owner proves who they are with their account password (`verify_identity`), which returns a
   short-lived token for this case and this session, and deletes nothing;
3. the owner confirms on a second screen (`delete_case`). All rules are checked again under a lock.

A case created by mistake or only for testing may skip the status and retention rules, if it was never
really used (`mistake_blockers`). It still needs a written reason, the password and the confirmation.

Refused attempts are recorded too. Audit entries are never deleted.
"""

import logging
from datetime import datetime, timedelta

from sqlalchemy import func, select, update
from sqlalchemy.orm import Session

from app.core.config import get_settings
from app.core.errors import ConflictError, ForbiddenError, ValidationFailed
from app.core.security import SessionToken, TokenError, check_deletion_token, create_deletion_token, has_password
from app.db.base import utcnow
from app.models import AuditLog, Case, CaseMember, CorrelationRun, EvidenceItem, EvidenceRecord, Finding, Person, Report, Statement, User
from app.schemas.cases import HOLD_LABELS, AffectedData, DeletionCheck, DeletionConfirm, DeletionVerified, case_status_label
from app.services import access, audit, passwords, storage
from app.services.cases import lock_case

log = logging.getLogger(__name__)

DELETABLE_STATUSES = ("solved", "archived")
WARNING = "Permanently deleting this case may remove its associated investigation records. This action cannot be undone."


def retention_ends(case: Case) -> datetime | None:
    """Records are kept for CASE_RETENTION_DAYS after the case was solved. None while it is open."""
    if case.status not in DELETABLE_STATUSES:
        return None
    closed = case.solved_at or case.status_changed_at or case.updated_at
    return closed + timedelta(days=get_settings().case_retention_days)


def blockers(case: Case) -> list[str]:
    """Every reason why this case cannot be permanently deleted now. Empty = allowed."""
    out = []
    if case.is_synthetic:
        out.append("The demonstration case cannot be deleted.")
    if case.status not in DELETABLE_STATUSES:
        out.append(f"The case is {case_status_label(case.status)}. Only a solved or archived case can be permanently deleted.")
    if case.hold_type:
        out.append(f"{HOLD_LABELS[case.hold_type]} in place: {case.hold_reason}. The records must be kept until it is released.")
    ends = retention_ends(case)
    if ends and ends > utcnow():
        days = get_settings().case_retention_days
        out.append(
            f"Retention policy: records are kept for {days} days after a case is solved. "
            f"This case can be permanently deleted from {ends:%d %b %Y}. Until then, keep it archived."
        )
    return out


def mistake_blockers(db: Session, case: Case) -> list[str]:
    """Why this case cannot be deleted as "created by mistake". A hold or any sign of real use rules it out."""
    out = []
    if case.is_synthetic:
        out.append("The demonstration case cannot be deleted.")
    if case.hold_type:
        out.append(f"{HOLD_LABELS[case.hold_type]} in place: {case.hold_reason}. The records must be kept until it is released.")
    members = db.scalar(select(func.count(CaseMember.id)).where(CaseMember.case_id == case.id)) or 0
    shared = db.scalar(select(AuditLog.id).where(AuditLog.case_id == case.id, AuditLog.action.in_(("access.added", "access.owner_transferred", "access.visibility_changed"))).limit(1))
    if members > 1 or shared:
        out.append("The case has been shared with another investigator.")
    if db.scalar(select(Report.id).where(Report.case_id == case.id).limit(1)):
        out.append("A report has been generated from this case.")
    return out


def affected_data(db: Session, case: Case) -> list[AffectedData]:
    def count(model, *where) -> int:  # noqa: ANN001, ANN002
        return db.scalar(select(func.count(model.id)).where(model.case_id == case.id, *where)) or 0

    def records(category: str) -> int:
        stmt = select(func.count(EvidenceRecord.id)).join(EvidenceItem, EvidenceItem.id == EvidenceRecord.evidence_item_id)
        return db.scalar(stmt.where(EvidenceRecord.case_id == case.id, EvidenceItem.category == category)) or 0

    rows = [
        ("Statements", count(Statement)),
        ("Evidence files", count(EvidenceItem)),
        ("GPS records", records("gps")),
        ("Call records", records("call")),
        ("Wi-Fi logs", records("wifi")),
        ("CCTV metadata", records("cctv")),
        ("Analysis runs", count(CorrelationRun)),
        ("Findings", count(Finding)),
        ("People and photographs", count(Person)),
        ("Generated reports", count(Report)),
        ("Timeline", None),
        ("Evidence Map", None),
    ]
    return [AffectedData(label=label, count=n) for label, n in rows]


def check(db: Session, case: Case, user: User) -> DeletionCheck:
    """What the investigator sees before starting: whether deletion is possible and, if not, why."""
    reasons = blockers(case)
    return DeletionCheck(
        can_delete=not reasons,
        reasons=reasons,
        deletable_from=retention_ends(case),
        retention_days=get_settings().case_retention_days,
        mistake_reasons=mistake_blockers(db, case),
        has_password=has_password(user.password_hash),
    )


def _record(db: Session, case: Case, user: User, action: str, summary: str, result: str, **details: object) -> None:
    audit.record(
        db, action=action, summary=summary, user=user, case_id=case.id, entity_type="case", entity_id=case.id,
        details={"result": result, **details},
    )


def _reject(db: Session, case: Case, user: User, reasons: list[str], error: type[ConflictError] | type[ForbiddenError]) -> None:
    _record(
        db, case, user, "case.deletion_rejected", f"Permanent deletion of case {case.case_number} was refused",
        "rejected", reasons=reasons,
    )
    db.commit()  # kept although the request itself fails
    raise error(" ".join(reasons))


def _authorised(db: Session, case_id: str, user: User, mistake: bool = False) -> Case:
    """The case, locked, if `user` may delete it now. Otherwise the refusal is recorded and raised."""
    case = access.require(db, user, case_id)
    if access.role_in(db, case.id, user) != "owner":
        _reject(db, case, user, ["Only the owner of this case can permanently delete it."], ForbiddenError)
    case = lock_case(db, case)
    if reasons := mistake_blockers(db, case) if mistake else blockers(case):
        _reject(db, case, user, reasons, ConflictError)
    return case


def verify_identity(db: Session, case_id: str, user: User, session: SessionToken, password: str, mistake_note: str = "") -> DeletionVerified:
    """Step 2: check the password. Deletes nothing."""
    note = mistake_note.strip()
    if note and len(note) < 5:
        raise ValidationFailed("Explain in a few words why this case is not needed.")
    case = _authorised(db, case_id, user, mistake=bool(note))
    _record(
        db, case, user, "case.deletion_requested", f"Asked to permanently delete case {case.case_number}", "requested",
        **({"created_by_mistake": note} if note else {}),
    )
    db.commit()
    passwords.reauthenticate(db, user, password, case_id=case.id, purpose=f"permanently delete case {case.case_number}")
    db.commit()
    token, expires = create_deletion_token(user.id, case.id, session.session_id, user.session_version, note)
    affected = affected_data(db, case)
    return DeletionVerified(
        verification_token=token,
        expires_at=expires,
        case_number=case.case_number,
        title=case.title,
        status=case.status,
        statements=affected[0].count or 0,
        evidence_items=affected[1].count or 0,
        affected=affected,
        warning=WARNING,
    )


def delete_case(db: Session, case_id: str, user: User, session: SessionToken, data: DeletionConfirm) -> bool:
    """Step 3: delete the case, its records and its files. Returns False if some files could not be removed."""
    try:
        note = check_deletion_token(data.verification_token, user.id, case_id, session.session_id, user.session_version)
        valid = True
    except TokenError:
        note, valid = "", False
    case = _authorised(db, case_id, user, mistake=bool(note))
    if not valid:
        _reject(db, case, user, ["Your identity check has expired or is not valid for this case. Enter your password again."], ForbiddenError)
    if not data.confirm:
        raise ValidationFailed("Confirm that you want to permanently delete this case.")
    if data.case_number.strip().upper() != case.case_number.upper():
        raise ValidationFailed("The Case ID you typed does not match this case.")

    number = case.case_number
    contents = {a.label: a.count for a in affected_data(db, case) if a.count is not None}
    _record(
        db, case, user, "case.erased", f"Permanently deleted case {number}", "deleted",
        status=case.status, title=case.title, confirmed_by="account password and final confirmation", contents=contents,
        **({"created_by_mistake": note} if note else {}),
    )
    db.flush()
    # The case row is about to go, so its audit entries need their own copy of the Case ID.
    db.execute(update(AuditLog).where(AuditLog.case_id == case_id).values(case_number=number))
    db.delete(case)  # everything that belongs to the case goes with it, in this one transaction
    db.commit()
    # Files go last: if the database step fails, no evidence has been lost.
    try:
        storage.delete_case_files(case_id)
    except OSError:
        log.exception("Case %s was deleted but some stored files could not be removed.", case_id)
        entry = audit.record(
            db, action="case.files_left", summary=f"Some stored files of deleted case {number} could not be removed",
            user=user, case_id=case_id, entity_type="case", entity_id=case_id, details={"result": "failed", "folder": f"cases/{case_id}"},
        )
        entry.case_number = number
        db.commit()
        return False
    return True
