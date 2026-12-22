"""Who may do what in a case. Every case-related request is authorised here, on the server.

Roles are ordered; each one includes everything the roles before it may do:
  viewer   read the case, its records and its reports
  analyst  + upload evidence, run analysis, review findings, generate reports
  editor   + edit case details, people and places, statements and claims
  owner    + manage access, hand over ownership, change the Case ID, permanently delete

An archived case is read-only for everyone until it is restored.

Someone who is not a member gets exactly the same answer as for an ID that does not exist,
so a guessed ID reveals nothing. A member whose role is too low gets a 403.
"""

from sqlalchemy import Select, func, or_, select
from sqlalchemy.orm import Session

from app.core.errors import ConflictError, ForbiddenError, NotFoundError
from app.models import AuditLog, Case, CaseMember, EvidenceItem, User
from app.services import audit, departments

ROLES = ("viewer", "analyst", "editor", "owner")
CASE_NOT_FOUND = "Case not found."
ARCHIVED_MESSAGE = "This case is archived and read-only. Restore it before making changes."


# ---- checks -----------------------------------------------------------------


def role_in(db: Session, case_id: str, user: User) -> str | None:
    return db.scalar(select(CaseMember.role).where(CaseMember.case_id == case_id, CaseMember.user_id == user.id))


def require(
    db: Session, user: User, case_id: str, role: str = "viewer", *, not_found: str = CASE_NOT_FOUND, allow_archived: bool = False
) -> Case:
    """Return the case if `user` has at least `role` in it.

    Work that changes the case (analyst, editor) is refused while it is archived, unless allow_archived.
    `not_found` must be the message used when the requested item itself does not exist.
    """
    case = db.get(Case, case_id)
    mine = role_in(db, case_id, user) if case else None
    if case is None or mine is None:
        raise NotFoundError(not_found)
    if ROLES.index(mine) < ROLES.index(role):
        raise ForbiddenError(f"Your role in this case is {mine.capitalize()}. This action needs the {role.capitalize()} role or higher."
                             if role != "owner" else "Only the owner of this case can do this.")
    if case.status == "archived" and role in ("analyst", "editor") and not allow_archived:
        raise ConflictError(ARCHIVED_MESSAGE)
    return case


def member_case_ids(user: User) -> Select[tuple[str]]:
    """Every case the user belongs to."""
    return select(CaseMember.case_id).where(CaseMember.user_id == user.id)


def unarchived_case_ids(user: User) -> Select[tuple[str]]:
    """The user's cases that are not archived: what they are working on."""
    return select(Case.id).where(Case.status != "archived", Case.id.in_(member_case_ids(user)))


def unapproved_evidence_event():  # noqa: ANN201
    """Shared reports and viewer activity must not disclose unapproved evidence."""
    return select(EvidenceItem.id).where(
        EvidenceItem.id == AuditLog.entity_id,
        AuditLog.entity_type == "evidence",
        EvidenceItem.approval_status != "approved",
    ).exists()


def visible_audit(user: User):  # noqa: ANN201
    """Activity in the user's cases, in cases they permanently deleted, and their own sign-ins."""
    erased_by_me = select(AuditLog.case_id).where(AuditLog.action == "case.erased", AuditLog.user_id == user.id)
    return or_(
        AuditLog.case_id.in_(member_case_ids(user)) & ~(
            AuditLog.case_id.in_(member_case_ids(user).where(CaseMember.role == "viewer")) & unapproved_evidence_event()
        ),
        AuditLog.case_id.in_(erased_by_me),
        AuditLog.case_id.is_(None) & (AuditLog.user_id == user.id),
    )


# ---- membership -------------------------------------------------------------


def add_owner(db: Session, case: Case, user: User) -> None:
    db.add(CaseMember(case_id=case.id, user_id=user.id, role="owner", added_by_id=user.id))


def share_demo_case(db: Session, user: User) -> None:
    """The demonstration case is fictional, so every investigator may try it out."""
    for case_id in db.scalars(select(Case.id).where(Case.is_synthetic, Case.id.not_in(member_case_ids(user)))):
        db.add(CaseMember(case_id=case_id, user_id=user.id, role="viewer"))


def list_members(db: Session, case: Case, user: User) -> list[tuple[CaseMember, User]]:
    stmt = (
        select(CaseMember, User)
        .join(User, User.id == CaseMember.user_id)
        .where(CaseMember.case_id == case.id)
        .order_by(CaseMember.created_at)
    )
    if case.is_synthetic:  # shared with everyone: do not turn it into a directory of investigators
        stmt = stmt.where(or_(CaseMember.role == "owner", CaseMember.user_id == user.id))
    rows = [(m, u) for m, u in db.execute(stmt)]
    return sorted(rows, key=lambda r: -ROLES.index(r[0].role))


def _find_investigator(db: Session, identifier: str) -> User:
    ident = identifier.strip()
    match = User.email == ident.lower() if "@" in ident else func.upper(User.badge_id) == ident.upper()
    user = db.scalar(select(User).where(match, User.is_active, User.is_demo.is_(False)))
    if user is None:
        raise NotFoundError("No registered investigator has that email or Investigator ID. They need to create an account first.")
    return user


def get_member(db: Session, case: Case, member_id: str) -> tuple[CaseMember, User]:
    member = db.get(CaseMember, member_id)
    if member is None or member.case_id != case.id:
        raise NotFoundError("This person does not have access to the case.")
    if member.role == "owner":
        raise ConflictError("The owner's access cannot be changed.")
    user = db.get(User, member.user_id)
    assert user
    return member, user


def _label(user: User) -> str:
    return f"{user.full_name} ({user.badge_id})" if user.badge_id else user.full_name


def add_member(db: Session, case: Case, owner: User, identifier: str, role: str = "viewer") -> tuple[CaseMember, User]:
    user = _find_investigator(db, identifier)
    member = grant_membership(db, case, owner, user, role)
    db.commit()
    return member, user


def grant_membership(db: Session, case: Case, owner: User, user: User, role: str = "viewer") -> CaseMember:
    """Add access, notification and audit entry in the caller's transaction."""
    departments.check_assignment(owner, user)
    if role_in(db, case.id, user):
        raise ConflictError(f"{user.full_name} already has access to this case.")
    member = CaseMember(case_id=case.id, user_id=user.id, role=role, added_by_id=owner.id)
    db.add(member)
    if user.posting_status == "verified":
        departments.notify(db, user, f"You have {role} access to {case.case_number}.", case.id)
    db.flush()
    _record(db, case, owner, "access.added", f"Gave {_label(user)} {role.capitalize()} access", user, {"role": role})
    return member


def change_role(db: Session, case: Case, owner: User, member_id: str, role: str) -> tuple[CaseMember, User]:
    member, user = get_member(db, case, member_id)
    if member.role != role:
        if ROLES.index(role) > ROLES.index(member.role):
            departments.check_assignment(owner, user)
        if user.posting_status == "verified":
            departments.notify(db, user, f"Your role in {case.case_number} changed to {role}.", case.id)
        before, member.role = member.role, role
        _record(
            db, case, owner, "access.role_changed",
            f"Changed {_label(user)} from {before.capitalize()} to {role.capitalize()}", user, {"before": before, "after": role},
        )
        db.commit()
    return member, user


def remove_member(db: Session, case: Case, owner: User, member_id: str) -> User:
    member, user = get_member(db, case, member_id)
    _record(db, case, owner, "access.removed", f"Removed {_label(user)} ({member.role.capitalize()}) from the case", user, {"role": member.role})
    if user.posting_status == "verified":
        departments.notify(db, user, "Your access to a case has been removed.")
    db.delete(member)
    db.commit()
    return user


def transfer_owner(db: Session, case: Case, owner: User, member_id: str) -> User:
    """Hand the case over to someone who already has access. The previous owner stays on as Editor."""
    if case.is_synthetic:
        raise ConflictError("The demonstration case keeps its system owner.")
    member, new = get_member(db, case, member_id)
    departments.check_assignment(owner, new)
    if not new.is_active or new.is_demo:
        raise ConflictError("This account cannot own a case.")
    mine = db.scalar(select(CaseMember).where(CaseMember.case_id == case.id, CaseMember.role == "owner"))
    if mine is None or mine.user_id != owner.id:
        raise ConflictError("The ownership of this case has just changed. Reload the page.")
    mine.role = "editor"
    db.flush()  # a case has one owner at a time
    member.role = "owner"
    departments.notify(db, new, f"You are now the owner of {case.case_number}.", case.id)
    _record(
        db, case, owner, "access.owner_transferred", f"Transferred ownership from {_label(owner)} to {_label(new)}", new,
        {"before": _label(owner), "after": _label(new), "confirmed_by": "account password"},
    )
    db.commit()
    return new


def assign_owner(db: Session, case: Case, identifier: str) -> User:
    """Server administrators only (see app/assign_owner.py), for when the owner cannot do it themselves."""
    if case.is_synthetic:
        raise ConflictError("The demonstration case keeps its system owner.")
    new = _find_investigator(db, identifier)
    old = db.scalar(select(CaseMember).where(CaseMember.case_id == case.id, CaseMember.role == "owner"))
    if old and old.user_id == new.id:
        raise ConflictError(f"{new.full_name} already owns this case.")
    details: dict = {"previous_owner_id": old.user_id if old else None}
    if old:
        previous = db.get(User, old.user_id)
        if previous and previous.is_active and not previous.is_demo:
            old.role = "editor"
        else:
            db.delete(old)
        db.flush()
    member = db.scalar(select(CaseMember).where(CaseMember.case_id == case.id, CaseMember.user_id == new.id))
    if member:
        member.role = "owner"
    else:
        db.add(CaseMember(case_id=case.id, user_id=new.id, role="owner"))
    _record(db, case, None, "access.owner_assigned", f"Server administrator made {_label(new)} the owner of the case", new, details)
    db.commit()
    return new


def _record(db: Session, case: Case, actor: User | None, action: str, summary: str, subject: User, details: dict) -> None:
    audit.record(
        db, action=action, summary=summary, user=actor, case_id=case.id, entity_type="user", entity_id=subject.id,
        details={"investigator_id": subject.badge_id, **details},
    )
