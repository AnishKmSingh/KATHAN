from typing import Literal

from fastapi import APIRouter
from pydantic import BaseModel, Field
from sqlalchemy import func, select

from app.api.deps import DB, CurrentUser
from app.core.errors import NotFoundError, ValidationFailed
from app.models import Case, CaseMember, User
from app.schemas.auth import DEPARTMENTS, DEPARTMENT_RANKS, PostingInput, UserOut
from app.services import access, audit, departments

router = APIRouter(prefix="/department", tags=["department"])


@router.get("/catalogue")
def catalogue(db: DB) -> dict:
    units = {}
    for key, posting in db.execute(select(User.unit_key, User.posting).where(
        User.is_active, User.is_supervisor, User.posting_status == "verified",
    )):
        if key and posting:
            units[key] = {name: posting[name] for name in ("state", "district", "station", "department")}
    return {"departments": DEPARTMENTS, "ranks": DEPARTMENT_RANKS, "units": [units[key] for key in sorted(units)]}


@router.post("/posting")
def submit(data: PostingInput, db: DB, user: CurrentUser) -> UserOut:
    departments.submit(db, user, data)
    db.commit()
    return UserOut.model_validate(user)


@router.get("/staff")
def staff(db: DB, user: CurrentUser) -> list[dict]:
    departments.require_supervisor(user)
    counts = (select(func.count(CaseMember.id)).join(Case, Case.id == CaseMember.case_id)
              .where(CaseMember.user_id == User.id, Case.status != "archived", ~Case.is_synthetic)
              .correlate(User).scalar_subquery())
    rows = db.execute(select(User, counts).where(
        User.unit_key == user.unit_key, User.is_active, ~User.is_demo,
        User.posting_status.in_(["verified", "pending"]),
    ).order_by(User.posting_status, User.full_name))
    return [dict(id=u.id, name=u.full_name, badge=u.badge_id, posting=u.posting,
                 status=u.posting_status, cases=count, supervisor=u.is_supervisor) for u, count in rows]


class Decision(BaseModel):
    case_ids: list[str] = Field(default_factory=list, max_length=100)
    status: Literal["verified", "correction", "rejected"]
    note: str = Field(default="", max_length=500)


@router.post("/staff/{staff_id}")
def review(staff_id: str, data: Decision, db: DB, user: CurrentUser) -> dict:
    db.refresh(user, with_for_update=True)
    departments.require_supervisor(user)
    target = db.scalar(select(User).where(
        User.id == staff_id, User.unit_key == user.unit_key, User.is_active, User.id != user.id,
        User.posting_status == "pending",
    ).with_for_update())
    if not target:
        raise NotFoundError("No pending request in your unit.")
    note = data.note.strip()
    if data.status != "verified" and not note:
        raise ValidationFailed("Give a reason for this decision.")
    if data.case_ids and data.status != "verified":
        raise ValidationFailed("Only verified staff may receive cases.")
    target.posting_status = data.status
    for case_id in sorted(set(data.case_ids)):
        case = access.require(db, user, case_id, "owner")
        db.refresh(case, with_for_update=True)
        if case.is_synthetic or case.status == "archived":
            raise ValidationFailed("Select a current, non-demo case.")
        access.grant_membership(db, case, user, target)
    target.posting_note = note
    summary = {"verified": "Posting verified", "correction": "Posting correction requested",
               "rejected": "Posting rejected"}[data.status]
    audit.record(db, user=user, action="posting." + data.status, summary=summary, entity_id=target.id,
                 entity_type="user", details={"note": note, "posting": target.posting})
    departments.notify(db, target, summary + (". " + note if note else ""))
    db.commit()
    return {"status": data.status}
