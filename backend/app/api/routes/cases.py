from fastapi import APIRouter, Query, status

from app.api.deps import DB, CaseDep, CurrentUser
from app.api.routes.auth import challenge_out
from app.models import User
from app.schemas.auth import OtpChallengeOut
from app.schemas.cases import (
    CASE_CATEGORIES,
    CaseCodeRequest,
    CaseCreate,
    CaseDeleteConfirm,
    CaseDetail,
    CaseEraseConfirm,
    CaseSummary,
    CaseUpdate,
    DeletedCase,
    LocationIn,
    LocationOut,
    PersonIn,
    PersonOut,
    PersonUpdate,
)
from app.schemas.common import Message
from app.services import cases as svc
from app.services import deletion

router = APIRouter(tags=["cases"])


def _detail(db, case, user: User) -> CaseDetail:  # noqa: ANN001
    creator = db.get(User, case.created_by_id) if case.created_by_id else None
    detail = CaseDetail.model_validate(case)
    detail.stats = svc.case_stats(db, case.id)
    detail.is_owner = deletion.is_owner(case, user)
    detail.created_by_name = creator.full_name if creator else None
    return detail


@router.get("/cases/categories", response_model=list[str])
def categories(_user: CurrentUser) -> list[str]:
    return CASE_CATEGORIES


@router.get("/cases", response_model=list[CaseSummary])
def list_cases(db: DB, user: CurrentUser, q: str | None = None, status_: str | None = Query(None, alias="status")) -> list[CaseSummary]:
    out = []
    for case in svc.list_cases(db, q, status_):
        summary = CaseSummary.model_validate(case)
        summary.stats = svc.case_stats(db, case.id)
        summary.is_owner = deletion.is_owner(case, user)
        out.append(summary)
    return out


# ---- deletion (must come before /cases/{case_id}) ---------------------------


@router.get("/cases/deleted", response_model=list[DeletedCase])
def deleted_cases(db: DB, user: CurrentUser) -> list[DeletedCase]:
    """The signed-in investigator's own deleted cases."""
    out = []
    for case in deletion.list_deleted(db, user):
        fields = {k: getattr(case, k) for k in DeletedCase.model_fields if hasattr(case, k)}
        out.append(
            DeletedCase(**fields, stats=svc.case_stats(db, case.id), is_owner=True, erasable_from=deletion.erasable_from(case))
        )
    return out


@router.post("/cases/{case_id}/delete/request-otp", response_model=OtpChallengeOut)
def request_delete_code(case_id: str, data: CaseCodeRequest, db: DB, user: CurrentUser) -> OtpChallengeOut:
    """Email the case creator a code that confirms the deletion of this closed case."""
    return challenge_out(deletion.request_delete_code(db, deletion.get_case_any(db, case_id), user, data.case_number))


@router.post("/cases/{case_id}/delete", response_model=Message)
def delete_case(case_id: str, data: CaseDeleteConfirm, db: DB, user: CurrentUser) -> Message:
    """Move a closed case to Deleted cases. It can be restored."""
    deletion.delete_case(db, deletion.get_case_any(db, case_id, lock=True), user, data)
    return Message(message="Case moved to Deleted cases.")


@router.post("/cases/{case_id}/restore", response_model=Message)
def restore_case(case_id: str, db: DB, user: CurrentUser) -> Message:
    deletion.restore_case(db, deletion.get_case_any(db, case_id, lock=True), user)
    return Message(message="Case restored.")


@router.post("/cases/{case_id}/erase/request-otp", response_model=OtpChallengeOut)
def request_erase_code(case_id: str, data: CaseCodeRequest, db: DB, user: CurrentUser) -> OtpChallengeOut:
    return challenge_out(deletion.request_erase_code(db, deletion.get_case_any(db, case_id), user, data.case_number))


@router.post("/cases/{case_id}/erase", response_model=Message)
def erase_case(case_id: str, data: CaseEraseConfirm, db: DB, user: CurrentUser) -> Message:
    """Permanently delete the case and its files, after the retention period. Cannot be undone."""
    case = deletion.get_case_any(db, case_id, lock=True)
    if deletion.erase_case(db, case, user, data.challenge_id, data.code):
        return Message(message="Case permanently deleted.")
    return Message(message="Case permanently deleted, but some stored files could not be removed. Check the server log.")


# ---- one case ---------------------------------------------------------------


@router.post("/cases", response_model=CaseDetail, status_code=status.HTTP_201_CREATED)
def create_case(data: CaseCreate, db: DB, user: CurrentUser) -> CaseDetail:
    return _detail(db, svc.create_case(db, data, user), user)


@router.get("/cases/{case_id}", response_model=CaseDetail)
def get_case(case: CaseDep, db: DB, user: CurrentUser) -> CaseDetail:
    svc.touch_case(db, case)
    return _detail(db, case, user)


@router.patch("/cases/{case_id}", response_model=CaseDetail)
def update_case(case: CaseDep, data: CaseUpdate, db: DB, user: CurrentUser) -> CaseDetail:
    return _detail(db, svc.update_case(db, case, data, user), user)


@router.post("/cases/{case_id}/persons", response_model=PersonOut, status_code=status.HTTP_201_CREATED)
def add_person(case: CaseDep, data: PersonIn, db: DB, user: CurrentUser) -> PersonOut:
    return PersonOut.model_validate(svc.add_person(db, case, data, user))


@router.patch("/persons/{person_id}", response_model=PersonOut)
def update_person(person_id: str, data: PersonUpdate, db: DB, user: CurrentUser) -> PersonOut:
    return PersonOut.model_validate(svc.update_person(db, svc.get_person(db, person_id), data, user))


@router.delete("/persons/{person_id}", response_model=Message)
def delete_person(person_id: str, db: DB, user: CurrentUser) -> Message:
    svc.delete_person(db, svc.get_person(db, person_id), user)
    return Message(message="Person removed.")


@router.post("/cases/{case_id}/locations", response_model=LocationOut, status_code=status.HTTP_201_CREATED)
def add_location(case: CaseDep, data: LocationIn, db: DB, user: CurrentUser) -> LocationOut:
    return LocationOut.model_validate(svc.add_location(db, case, data, user))


@router.delete("/locations/{location_id}", response_model=Message)
def delete_location(location_id: str, db: DB, user: CurrentUser) -> Message:
    svc.delete_location(db, location_id, user)
    return Message(message="Location removed.")
