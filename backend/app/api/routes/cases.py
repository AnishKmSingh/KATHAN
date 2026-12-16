from fastapi import APIRouter, File, Form, Query, UploadFile, status
from fastapi.responses import FileResponse

from app.api.deps import DB, CurrentUser, EditorCase, OwnedCase, ViewCase
from app.api.routes.auth import challenge_out
from app.core.errors import NotFoundError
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
    CaseStatusChange,
    CaseUpdate,
    CaseUrgency,
    DeletedCase,
    LocationIn,
    LocationOut,
    MemberAdd,
    MemberOut,
    MemberRoleUpdate,
    PersonIn,
    PersonOut,
    PersonUpdate,
)
from app.schemas.common import Message
from app.services import cases as svc
from app.services import access, deletion, photos, storage

router = APIRouter(tags=["cases"])


def _detail(db, case, user: User) -> CaseDetail:  # noqa: ANN001
    creator = db.get(User, case.created_by_id) if case.created_by_id else None
    detail = CaseDetail.model_validate(case)
    detail.stats = svc.case_stats(db, case.id)
    detail.my_role = access.role_in(db, case.id, user)
    detail.created_by_name = creator.full_name if creator else None
    changer = db.get(User, case.status_changed_by_id) if case.status_changed_by_id else None
    detail.status_changed_by_name = changer.full_name if changer else None
    return detail


@router.get("/cases/categories", response_model=list[str])
def categories(_user: CurrentUser) -> list[str]:
    return CASE_CATEGORIES


@router.get("/cases", response_model=list[CaseSummary])
def list_cases(db: DB, user: CurrentUser, q: str | None = None, status_: str | None = Query(None, alias="status")) -> list[CaseSummary]:
    out = []
    for case in svc.list_cases(db, user, q, status_):
        summary = CaseSummary.model_validate(case)
        summary.stats = svc.case_stats(db, case.id)
        summary.my_role = access.role_in(db, case.id, user)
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
            DeletedCase(**fields, stats=svc.case_stats(db, case.id), my_role="owner", erasable_from=deletion.erasable_from(case))
        )
    return out


@router.post("/cases/{case_id}/delete/request-otp", response_model=OtpChallengeOut)
def request_delete_code(case_id: str, data: CaseCodeRequest, db: DB, user: CurrentUser) -> OtpChallengeOut:
    """Email the case owner a code that confirms the deletion of this solved or on-hold case."""
    return challenge_out(deletion.request_delete_code(db, deletion.get_owned_case(db, case_id, user), user, data.case_number))


@router.post("/cases/{case_id}/delete", response_model=Message)
def delete_case(case_id: str, data: CaseDeleteConfirm, db: DB, user: CurrentUser) -> Message:
    """Move a solved or on-hold case to Deleted cases. It can be restored."""
    deletion.delete_case(db, deletion.get_owned_case(db, case_id, user, lock=True), user, data)
    return Message(message="Case moved to Deleted cases.")


@router.post("/cases/{case_id}/restore", response_model=Message)
def restore_case(case_id: str, db: DB, user: CurrentUser) -> Message:
    deletion.restore_case(db, deletion.get_owned_case(db, case_id, user, lock=True), user)
    return Message(message="Case restored.")


@router.post("/cases/{case_id}/erase/request-otp", response_model=OtpChallengeOut)
def request_erase_code(case_id: str, data: CaseCodeRequest, db: DB, user: CurrentUser) -> OtpChallengeOut:
    return challenge_out(deletion.request_erase_code(db, deletion.get_owned_case(db, case_id, user), user, data.case_number))


@router.post("/cases/{case_id}/erase", response_model=Message)
def erase_case(case_id: str, data: CaseEraseConfirm, db: DB, user: CurrentUser) -> Message:
    """Permanently delete the case and its files, after the retention period. Cannot be undone."""
    case = deletion.get_owned_case(db, case_id, user, lock=True)
    if deletion.erase_case(db, case, user, data.challenge_id, data.code):
        return Message(message="Case permanently deleted.")
    return Message(message="Case permanently deleted, but some stored files could not be removed. Check the server log.")


# ---- one case ---------------------------------------------------------------


@router.post("/cases", response_model=CaseDetail, status_code=status.HTTP_201_CREATED)
def create_case(data: CaseCreate, db: DB, user: CurrentUser) -> CaseDetail:
    return _detail(db, svc.create_case(db, data, user), user)


@router.get("/cases/{case_id}", response_model=CaseDetail)
def get_case(case: ViewCase, db: DB, user: CurrentUser) -> CaseDetail:
    svc.touch_case(db, case)
    return _detail(db, case, user)


@router.patch("/cases/{case_id}", response_model=CaseDetail)
def update_case(case: EditorCase, data: CaseUpdate, db: DB, user: CurrentUser) -> CaseDetail:
    return _detail(db, svc.update_case(db, case, data, user), user)


@router.post("/cases/{case_id}/status", response_model=CaseDetail)
def change_status(case: EditorCase, data: CaseStatusChange, db: DB, user: CurrentUser) -> CaseDetail:
    """Change the case status (recorded in the audit log). Solved needs confirm_solved=true."""
    return _detail(db, svc.set_status(db, case, data, user), user)


@router.post("/cases/{case_id}/urgent", response_model=CaseDetail)
def change_urgency(case: EditorCase, data: CaseUrgency, db: DB, user: CurrentUser) -> CaseDetail:
    return _detail(db, svc.set_urgent(db, case, data.is_urgent, user), user)


@router.post("/cases/{case_id}/persons", response_model=PersonOut, status_code=status.HTTP_201_CREATED)
def add_person(case: EditorCase, data: PersonIn, db: DB, user: CurrentUser) -> PersonOut:
    return PersonOut.model_validate(svc.add_person(db, case, data, user))


@router.patch("/persons/{person_id}", response_model=PersonOut)
def update_person(person_id: str, data: PersonUpdate, db: DB, user: CurrentUser) -> PersonOut:
    return PersonOut.model_validate(svc.update_person(db, svc.get_person(db, person_id, user, "editor"), data, user))


@router.delete("/persons/{person_id}", response_model=Message)
def delete_person(person_id: str, db: DB, user: CurrentUser) -> Message:
    svc.delete_person(db, svc.get_person(db, person_id, user, "editor"), user)
    return Message(message="Person removed.")


@router.post("/persons/{person_id}/photo", response_model=PersonOut)
def upload_person_photo(
    person_id: str,
    db: DB,
    user: CurrentUser,
    file: UploadFile = File(...),
    permission_confirmed: bool = Form(False),
) -> PersonOut:
    """Add or replace a person's photograph (JPG, PNG or WEBP). The uploader must confirm permission to use it."""
    person = svc.get_person(db, person_id, user, "editor")
    return PersonOut.model_validate(
        photos.set_photo(db, person, user, file.file, file.filename or "photo", permission_confirmed)
    )


@router.get("/persons/{person_id}/photo")
def get_person_photo(person_id: str, db: DB, user: CurrentUser) -> FileResponse:
    """The photograph, for signed-in members of the case only. Never cached by shared caches."""
    person = svc.get_person(db, person_id, user, "viewer")
    if not person.photo_path:
        raise NotFoundError("This person has no photograph.")
    return FileResponse(
        storage.absolute_path(person.photo_path),
        media_type="image/jpeg",
        headers={"Cache-Control": "private, no-store", "X-Content-Type-Options": "nosniff"},
    )


@router.delete("/persons/{person_id}/photo", response_model=PersonOut)
def delete_person_photo(person_id: str, db: DB, user: CurrentUser) -> PersonOut:
    return PersonOut.model_validate(photos.remove_photo(db, svc.get_person(db, person_id, user, "editor"), user))


@router.post("/cases/{case_id}/locations", response_model=LocationOut, status_code=status.HTTP_201_CREATED)
def add_location(case: EditorCase, data: LocationIn, db: DB, user: CurrentUser) -> LocationOut:
    return LocationOut.model_validate(svc.add_location(db, case, data, user))


@router.delete("/locations/{location_id}", response_model=Message)
def delete_location(location_id: str, db: DB, user: CurrentUser) -> Message:
    svc.delete_location(db, location_id, user)
    return Message(message="Location removed.")


# ---- access -----------------------------------------------------------------


def _member_out(db, member, member_user: User, viewer_is_owner: bool) -> MemberOut:  # noqa: ANN001
    added_by = db.get(User, member.added_by_id) if member.added_by_id else None
    return MemberOut(
        id=member.id,
        user_id=member.user_id,
        full_name=member_user.full_name,
        investigator_id=member_user.badge_id,
        email=member_user.email if viewer_is_owner else None,
        role=member.role,
        added_by_name=added_by.full_name if added_by else None,
        created_at=member.created_at,
        updated_at=member.updated_at,
    )


@router.get("/cases/{case_id}/members", response_model=list[MemberOut])
def list_members(case: ViewCase, db: DB, user: CurrentUser) -> list[MemberOut]:
    """Who has access to the case. Only the owner also sees email addresses."""
    owner = access.role_in(db, case.id, user) == "owner"
    return [_member_out(db, m, u, owner) for m, u in access.list_members(db, case, user)]


@router.post("/cases/{case_id}/members", response_model=MemberOut, status_code=status.HTTP_201_CREATED)
def add_member(case: OwnedCase, data: MemberAdd, db: DB, user: CurrentUser) -> MemberOut:
    """Give a registered investigator access, by email or Investigator ID."""
    return _member_out(db, *access.add_member(db, case, user, data.identifier, data.role), viewer_is_owner=True)


@router.patch("/cases/{case_id}/members/{member_id}", response_model=MemberOut)
def change_member_role(case: OwnedCase, member_id: str, data: MemberRoleUpdate, db: DB, user: CurrentUser) -> MemberOut:
    return _member_out(db, *access.change_role(db, case, user, member_id, data.role), viewer_is_owner=True)


@router.delete("/cases/{case_id}/members/{member_id}", response_model=Message)
def remove_member(case: OwnedCase, member_id: str, db: DB, user: CurrentUser) -> Message:
    removed = access.remove_member(db, case, user, member_id)
    return Message(message=f"{removed.full_name} no longer has access.")
