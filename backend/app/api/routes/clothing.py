"""Clothing descriptions from statements, and people in the case's CCTV ranked by clothing.

A clothing match is never an identification; every result carries that notice."""

from fastapi import APIRouter, Response, status

from app.api.deps import DB, CurrentUser, EditorCase, ViewCase
from app.models import Statement, User
from app.schemas.clothing import ClothingIn, ClothingMatches, ClothingOptions, ClothingOut, ClothingSuggestions, ClothingUpdate
from app.services import clothing as svc

router = APIRouter(tags=["clothing descriptions"])


def _out(db, d) -> ClothingOut:  # noqa: ANN001
    out = ClothingOut.model_validate(d)
    st = db.get(Statement, d.statement_id) if d.statement_id else None
    out.statement_title = st.title if st else None
    user = db.get(User, d.created_by_id) if d.created_by_id else None
    out.created_by = user.full_name if user else None
    out.carried = list(d.carried or [])
    return out


@router.get("/clothing/options", response_model=ClothingOptions)
def options(user: CurrentUser) -> ClothingOptions:
    return ClothingOptions(colours=list(svc.COLOURS), notice=svc.NOTICE)


@router.get("/cases/{case_id}/clothing", response_model=list[ClothingOut])
def list_descriptions(case: ViewCase, db: DB) -> list[ClothingOut]:
    return [_out(db, d) for d in svc.list_descriptions(db, case.id)]


@router.post("/cases/{case_id}/clothing", response_model=ClothingOut, status_code=status.HTTP_201_CREATED)
def add_description(body: ClothingIn, case: EditorCase, db: DB, user: CurrentUser) -> ClothingOut:
    return _out(db, svc.create_description(db, user, case.id, body.model_dump()))


@router.patch("/clothing/{description_id}", response_model=ClothingOut)
def update_description(description_id: str, body: ClothingUpdate, db: DB, user: CurrentUser) -> ClothingOut:
    return _out(db, svc.update_description(db, user, description_id, body.model_dump(exclude_unset=True)))


@router.delete("/clothing/{description_id}", status_code=204)
def delete_description(description_id: str, db: DB, user: CurrentUser) -> Response:
    svc.delete_description(db, user, description_id)
    return Response(status_code=204)


@router.get("/clothing/{description_id}/matches", response_model=ClothingMatches)
def matches(description_id: str, db: DB, user: CurrentUser) -> dict:
    return svc.matches(db, user, description_id)


@router.get("/statements/{statement_id}/clothing-suggestions", response_model=ClothingSuggestions)
def suggestions(statement_id: str, db: DB, user: CurrentUser) -> dict:
    return svc.statement_suggestions(db, user, statement_id)
