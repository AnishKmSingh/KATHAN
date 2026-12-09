from fastapi import APIRouter, Query, status

from app.api.deps import DB, CaseDep, CurrentUser
from app.models import User
from app.schemas.cases import (
    CASE_CATEGORIES,
    CaseCreate,
    CaseDetail,
    CaseSummary,
    CaseUpdate,
    LocationIn,
    LocationOut,
    PersonIn,
    PersonOut,
    PersonUpdate,
)
from app.schemas.common import Message
from app.services import cases as svc

router = APIRouter(tags=["cases"])


def _detail(db, case) -> CaseDetail:  # noqa: ANN001
    creator = db.get(User, case.created_by_id) if case.created_by_id else None
    detail = CaseDetail.model_validate(case)
    detail.stats = svc.case_stats(db, case.id)
    detail.created_by_name = creator.full_name if creator else None
    return detail


@router.get("/cases/categories", response_model=list[str])
def categories(_user: CurrentUser) -> list[str]:
    return CASE_CATEGORIES


@router.get("/cases", response_model=list[CaseSummary])
def list_cases(db: DB, _user: CurrentUser, q: str | None = None, status_: str | None = Query(None, alias="status")) -> list[CaseSummary]:
    out = []
    for case in svc.list_cases(db, q, status_):
        summary = CaseSummary.model_validate(case)
        summary.stats = svc.case_stats(db, case.id)
        out.append(summary)
    return out


@router.post("/cases", response_model=CaseDetail, status_code=status.HTTP_201_CREATED)
def create_case(data: CaseCreate, db: DB, user: CurrentUser) -> CaseDetail:
    return _detail(db, svc.create_case(db, data, user))


@router.get("/cases/{case_id}", response_model=CaseDetail)
def get_case(case: CaseDep, db: DB) -> CaseDetail:
    svc.touch_case(db, case)
    return _detail(db, case)


@router.patch("/cases/{case_id}", response_model=CaseDetail)
def update_case(case: CaseDep, data: CaseUpdate, db: DB, user: CurrentUser) -> CaseDetail:
    return _detail(db, svc.update_case(db, case, data, user))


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
