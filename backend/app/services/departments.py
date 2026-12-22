"""Staff postings. A designation never grants supervisor privileges."""
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.errors import ConflictError, ForbiddenError
from app.models import User
from app.models.user import StaffNotice
from app.schemas.auth import Posting
from app.services import audit


def notify(db: Session, user: User, message: str, case_id: str | None = None):
    db.add(StaffNotice(user_id=user.id, case_id=case_id, message=message))


def submit(db: Session, user: User, posting: Posting):
    db.refresh(user, with_for_update=True)
    if user.is_supervisor or user.posting_status in ("verified", "pending"):
        raise ConflictError("This posting is already active or awaiting review.")
    user.posting = posting.model_dump()
    user.department = posting.department
    fields = (posting.state, posting.district, posting.station, posting.department)
    user.unit_key = "|".join(" ".join(s.split()).lower() for s in fields)
    user.posting_status = "pending"
    user.posting_note = ""
    audit.record(db, user=user, action="posting.requested", summary="Submitted department posting",
                 entity_id=user.id, entity_type="user", details=user.posting)
    for supervisor in db.scalars(select(User).where(User.unit_key == user.unit_key, User.is_supervisor, User.is_active)):
        notify(db, supervisor, "A new posting is waiting for verification in My Department.")


def require_supervisor(user: User):
    if not user.is_supervisor or not user.unit_key or user.posting_status != "verified":
        raise ForbiddenError("Only an authorised unit supervisor can open this directory.")


def check_assignment(owner: User, target: User):
    if owner.posting_status == target.posting_status == "legacy":
        return
    if (owner.posting_status != "verified" or target.posting_status != "verified"
            or not owner.unit_key or target.unit_key != owner.unit_key):
        raise ForbiddenError("Choose a verified investigator in your own unit and department.")


def set_supervisor(db: Session, user: User, enabled: bool):
    db.refresh(user, with_for_update=True)
    if not user.posting or user.is_demo or not user.is_active:
        raise ConflictError("An active investigator must submit a posting first.")
    user.is_supervisor = enabled
    if enabled:
        user.posting_status = "verified"
        user.posting_note = ""
    summary = "Supervisor access granted" if enabled else "Supervisor access revoked"
    audit.record(db, user=None, action="posting.supervisor", summary=summary, entity_type="user",
                 entity_id=user.id, details={"enabled": enabled, "posting": user.posting})
    notify(db, user, summary)
    db.commit()
