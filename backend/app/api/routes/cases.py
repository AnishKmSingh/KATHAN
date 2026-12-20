from fastapi import APIRouter, Depends, File, Form, Query, UploadFile, status
from fastapi.responses import FileResponse

from app.api.deps import DB, ArchivableCase, CurrentSession, CurrentUser, EditorCase, OwnedCase, ViewCase
from app.core.errors import NotFoundError
from app.core.ratelimit import limit_password_attempts
from app.models import User
from app.schemas.cases import (
    CASE_CATEGORIES,
    CaseArchive,
    CaseCreate,
    CaseDetail,
    CaseNumberChange,
    CaseSummary,
    CaseStatusChange,
    CaseTitleMatch,
    CaseUpdate,
    CaseUrgency,
    CaseVisibilityChange,
    DeletionCheck,
    DeletionConfirm,
    DeletionVerified,
    DeletionVerify,
    HoldIn,
    LocationIn,
    LocationOut,
    MemberAdd,
    MemberOut,
    MemberRoleUpdate,
    OwnerTransfer,
    PasswordConfirm,
    PersonIn,
    PersonOut,
    PersonUpdate,
)
from app.schemas.common import Message
from app.services import cases as svc
from app.services import access, deletion, passwords, photos, storage

router = APIRouter(tags=["cases"])


def _detail(db, case, user: User) -> CaseDetail:  # noqa: ANN001
    creator = db.get(User, case.created_by_id) if case.created_by_id else None
    detail = CaseDetail.model_validate(case)
    detail.stats = svc.case_stats(db, case.id)
    detail.my_role = access.role_in(db, case.id, user)
    detail.created_by_name = creator.full_name if creator else None
    changer = db.get(User, case.status_changed_by_id) if case.status_changed_by_id else None
    detail.status_changed_by_name = changer.full_name if changer else None
    holder = db.get(User, case.hold_placed_by_id) if case.hold_placed_by_id else None
    detail.hold_placed_by_name = holder.full_name if holder else None
    return detail


@router.get("/cases/categories", response_model=list[str])
def categories(_user: CurrentUser) -> list[str]:
    return CASE_CATEGORIES


@router.get("/cases", response_model=list[CaseSummary])
def list_cases(
    db: DB, user: CurrentUser, q: str | None = None, status_: str | None = Query(None, alias="status"), shared: bool = False
) -> list[CaseSummary]:
    """The investigator's own cases, or with shared=true those shared with all verified investigators."""
    out = []
    for case in svc.list_cases(db, user, q, status_, shared):
        summary = CaseSummary.model_validate(case)
        summary.stats = svc.case_stats(db, case.id)
        summary.my_role = access.role_in(db, case.id, user)
        out.append(summary)
    return out


@router.get("/cases/same-title", response_model=list[CaseTitleMatch])
def same_title(title: str, db: DB, user: CurrentUser) -> list[CaseTitleMatch]:
    """Cases the investigator can already open with this title, to warn before creating another one."""
    return [CaseTitleMatch.model_validate(c) for c in svc.same_title(db, user, title)]


# ---- one case ---------------------------------------------------------------


@router.post("/cases", response_model=CaseDetail, status_code=status.HTTP_201_CREATED)
def create_case(data: CaseCreate, db: DB, user: CurrentUser) -> CaseDetail:
    return _detail(db, svc.create_case(db, data, user), user)


@router.get("/cases/{case_id}", response_model=CaseDetail)
def get_case(case: ViewCase, db: DB, user: CurrentUser) -> CaseDetail:
    if access.member_role(db, case.id, user):  # a shared viewer does not change the members' "Last opened"
        svc.touch_case(db, case)
    return _detail(db, case, user)


@router.patch("/cases/{case_id}", response_model=CaseDetail)
def update_case(case: EditorCase, data: CaseUpdate, db: DB, user: CurrentUser) -> CaseDetail:
    return _detail(db, svc.update_case(db, case, data, user), user)


@router.post("/cases/{case_id}/status", response_model=CaseDetail)
def change_status(case: EditorCase, data: CaseStatusChange, db: DB, user: CurrentUser) -> CaseDetail:
    """Change the case status (recorded in the audit log). Solved needs confirm_solved=true."""
    return _detail(db, svc.set_status(db, case, data, user), user)


@router.post("/cases/{case_id}/archive", response_model=CaseDetail)
def archive_case(case: ArchivableCase, data: CaseArchive, db: DB, user: CurrentUser) -> CaseDetail:
    """Move a solved case to Archived cases. Every record is kept; the case becomes read-only."""
    return _detail(db, svc.archive_case(db, case, user, data.confirm), user)


@router.post("/cases/{case_id}/restore", response_model=CaseDetail)
def restore_case(case: ArchivableCase, db: DB, user: CurrentUser) -> CaseDetail:
    """Bring an archived case back to Cases, as a solved case."""
    return _detail(db, svc.restore_case(db, case, user), user)


@router.post("/cases/{case_id}/hold", response_model=CaseDetail)
def place_hold(case: ArchivableCase, data: HoldIn, db: DB, user: CurrentUser) -> CaseDetail:
    """Place a legal or investigation hold, which forbids permanent deletion."""
    return _detail(db, svc.place_hold(db, case, data, user), user)


@router.post("/cases/{case_id}/hold/release", response_model=CaseDetail, dependencies=[Depends(limit_password_attempts)])
def release_hold(case: OwnedCase, data: PasswordConfirm, db: DB, user: CurrentUser) -> CaseDetail:
    return _detail(db, svc.release_hold(db, case, data.password.get_secret_value(), user), user)


@router.post("/cases/{case_id}/case-number", response_model=CaseDetail, dependencies=[Depends(limit_password_attempts)])
def change_case_number(case: OwnedCase, data: CaseNumberChange, db: DB, user: CurrentUser) -> CaseDetail:
    return _detail(db, svc.change_case_number(db, case, data.case_number, data.password.get_secret_value(), user), user)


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


# ---- permanent deletion -----------------------------------------------------


@router.get("/cases/{case_id}/deletion", response_model=DeletionCheck)
def deletion_check(case: OwnedCase, db: DB, user: CurrentUser) -> DeletionCheck:
    """Whether the case may be permanently deleted now and, if not, every reason why."""
    return deletion.check(db, case, user)


@router.post(
    "/cases/{case_id}/deletion/verify", response_model=DeletionVerified, dependencies=[Depends(limit_password_attempts)]
)
def verify_deletion(case_id: str, data: DeletionVerify, db: DB, user: CurrentUser, session: CurrentSession) -> DeletionVerified:
    """Check the owner's password. Deletes nothing: returns what the final confirmation must show."""
    return deletion.verify_identity(db, case_id, user, session, data.password.get_secret_value(), data.mistake_note)


@router.post("/cases/{case_id}/deletion/confirm", response_model=Message)
def confirm_deletion(case_id: str, data: DeletionConfirm, db: DB, user: CurrentUser, session: CurrentSession) -> Message:
    """The final confirmation. Permanently deletes the case, its records and its files. Cannot be undone."""
    if deletion.delete_case(db, case_id, user, session, data):
        return Message(message="Case permanently deleted.")
    return Message(message="Case permanently deleted, but some stored files could not be removed. Check the server log.")


# ---- access -----------------------------------------------------------------


def _member_out(db, member, member_user: User, viewer_is_owner: bool) -> MemberOut:  # noqa: ANN001
    added_by = db.get(User, member.added_by_id) if member.added_by_id else None
    return MemberOut(
        id=member.id,
        user_id=member.user_id,
        full_name=member_user.full_name,
        investigator_id=member_user.badge_id,
        is_verified=member_user.is_verified,
        email=member_user.email if viewer_is_owner else None,
        role=member.role,
        added_by_name=added_by.full_name if added_by else None,
        created_at=member.created_at,
        updated_at=member.updated_at,
    )


@router.post("/cases/{case_id}/visibility", response_model=CaseDetail)
def change_visibility(case: OwnedCase, data: CaseVisibilityChange, db: DB, user: CurrentUser) -> CaseDetail:
    """Share the case, read-only, with all verified investigators, or make it private again."""
    return _detail(db, access.set_visibility(db, case, user, data.visibility, data.confirm), user)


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


@router.post("/cases/{case_id}/owner", response_model=Message, dependencies=[Depends(limit_password_attempts)])
def transfer_owner(case: OwnedCase, data: OwnerTransfer, db: DB, user: CurrentUser) -> Message:
    """Hand the case over to someone who already has access. Needs the owner's password."""
    access.get_member(db, case, data.member_id)  # before asking for the password
    passwords.reauthenticate(
        db, user, data.password.get_secret_value(), case_id=case.id, purpose=f"transfer ownership of case {case.case_number}"
    )
    new = access.transfer_owner(db, case, user, data.member_id)
    return Message(message=f"{new.full_name} is now the owner. You keep Editor access.")


@router.delete("/cases/{case_id}/members/{member_id}", response_model=Message)
def remove_member(case: OwnedCase, member_id: str, db: DB, user: CurrentUser) -> Message:
    removed = access.remove_member(db, case, user, member_id)
    if access.role_in(db, case.id, removed):
        return Message(message=f"{removed.full_name} is no longer a member, but can still view the case because it is shared with all verified investigators.")
    return Message(message=f"{removed.full_name} no longer has access.")
