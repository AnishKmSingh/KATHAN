"""Search across cases. Only the investigator's own cases are searched; see app/services/cross_case.py."""

from fastapi import APIRouter, Query

from app.api.deps import DB, CurrentUser
from app.schemas.cross_case import ActivityEntry, CrossCaseEntity, PhotoChoice, SearchKind, SearchResult, VerifyRequest
from app.services import cross_case as svc

router = APIRouter(prefix="/cross-case", tags=["search across cases"])


@router.get("/search", response_model=SearchResult)
def search(db: DB, user: CurrentUser, kind: SearchKind, q: str = Query(min_length=1, max_length=200)) -> SearchResult:
    return svc.search(db, user, kind, q)


@router.get("/activity", response_model=list[ActivityEntry])
def activity(db: DB, user: CurrentUser, kind: SearchKind, q: str = Query(min_length=1, max_length=200), key: str = Query(max_length=300)) -> list[ActivityEntry]:
    return svc.activity(db, user, kind, q, key)


@router.get("/photos", response_model=list[PhotoChoice])
def photos(db: DB, user: CurrentUser) -> list[PhotoChoice]:
    """People with a photograph in the investigator's cases, to choose a reference for a face search."""
    return svc.photo_choices(db, user)


@router.post("/verifications", response_model=CrossCaseEntity)
def verify(data: VerifyRequest, db: DB, user: CurrentUser) -> CrossCaseEntity:
    return svc.verify(db, user, data)
