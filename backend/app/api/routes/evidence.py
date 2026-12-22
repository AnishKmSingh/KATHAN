from datetime import datetime

from fastapi import APIRouter, File, Form, HTTPException, Query, UploadFile, status
from fastapi.responses import FileResponse
from sqlalchemy import select

from app.api.deps import DB, AnalystCase, CurrentSession, CurrentUser, ViewCase
from app.core.errors import NotFoundError
from app.core.security import TokenError, create_media_token, decode_media_token
from app.core.streaming import GuardedFileResponse
from app.db.base import utcnow
from app.db.session import get_sessionmaker
from app.models import Case, CaseMember, EvidenceItem, EvidenceNotification, RevokedSession, User
from app.schemas.evidence import (
    CustodyOut,
    EvidenceDecision,
    NotificationOut,
    EvidenceItemDetail,
    EvidenceItemOut,
    EvidenceRecordOut,
    EvidenceRecordPage,
    EvidenceUpdate,
    EvidenceVersion,
    MediaLink,
    RecordWithSource,
    VideoEvent,
)
from app.models.user import StaffNotice
from app.services import access, analysis, custody
from app.services import evidence as svc
from app.services import storage
from app.services import video as video_svc

router = APIRouter(tags=["evidence"])


def _out(db, item, detail: bool = False):  # noqa: ANN001, ANN202
    model = EvidenceItemDetail if detail else EvidenceItemOut
    out = model.model_validate(item)
    case = db.get(Case, item.case_id)
    uploader = db.get(User, item.uploaded_by_id) if item.uploaded_by_id else None
    out.case_number = case.case_number if case else None
    out.uploaded_by_name = uploader.full_name if uploader else None
    return out


@router.get("/evidence/categories")
def categories(_user: CurrentUser) -> dict[str, str]:
    return svc.CATEGORY_LABELS


@router.get("/evidence", response_model=list[EvidenceItemOut])
def list_all_evidence(
    db: DB, user: CurrentUser, case_id: str | None = None, category: str | None = None, q: str | None = None
) -> list[EvidenceItemOut]:
    return [_out(db, i) for i in svc.list_items(db, user, case_id, category, q)]


@router.get("/cases/{case_id}/evidence", response_model=list[EvidenceItemOut])
def list_case_evidence(case: ViewCase, db: DB, user: CurrentUser, category: str | None = None, q: str | None = None) -> list[EvidenceItemOut]:
    return [_out(db, i) for i in svc.list_items(db, user, case.id, category, q)]


@router.post("/cases/{case_id}/evidence", response_model=EvidenceItemDetail, status_code=status.HTTP_201_CREATED)
def upload_evidence(
    case: AnalystCase,
    db: DB,
    user: CurrentUser,
    file: UploadFile = File(...),
    category: str = Form(...),
    title: str | None = Form(None),
    source_description: str = Form(""),
    camera_id: str | None = Form(None),
    camera_location: str | None = Form(None),
    recording_started_at: datetime | None = Form(None),
) -> EvidenceItemDetail:
    item = svc.upload_evidence(
        db,
        case,
        user,
        file=file.file,
        filename=file.filename or "upload",
        mime_type=file.content_type,
        category=category,
        title=title,
        source_description=source_description,
        camera_id=camera_id,
        camera_location=camera_location,
        recording_started_at=recording_started_at,
    )
    return _out(db, item, detail=True)


@router.get("/evidence/{item_id}", response_model=EvidenceItemDetail)
def get_evidence(item_id: str, db: DB, user: CurrentUser) -> EvidenceItemDetail:
    item = svc.get_item(db, item_id, user)
    custody.record_view(db, item, user)
    return _out(db, item, detail=True)


@router.patch("/evidence/{item_id}", response_model=EvidenceItemDetail)
def edit_evidence(item_id: str, data: EvidenceUpdate, db: DB, user: CurrentUser) -> EvidenceItemDetail:
    """Correct the details. The stored file and its hash are not touched."""
    return _out(db, svc.update_details(db, svc.get_item(db, item_id, user, "analyst"), data, user), detail=True)


@router.post("/evidence/{item_id}/replace", response_model=EvidenceItemDetail, status_code=status.HTTP_201_CREATED)
def replace_evidence_file(
    item_id: str,
    db: DB,
    user: CurrentUser,
    file: UploadFile = File(...),
    reason: str = Form(""),
    confirm: bool = Form(False),
    category: str | None = Form(None),
) -> EvidenceItemDetail:
    """Upload the correct file as a new version. The existing file is superseded, never removed."""
    item = svc.replace_file(
        db,
        svc.get_item(db, item_id, user, "analyst"),
        user,
        file=file.file,
        filename=file.filename or "upload",
        mime_type=file.content_type,
        category=category,
        reason=reason,
        confirm=confirm,
    )
    return _out(db, item, detail=True)


@router.get("/evidence/{item_id}/versions", response_model=list[EvidenceVersion])
def evidence_versions(item_id: str, db: DB, user: CurrentUser) -> list[EvidenceVersion]:
    return custody.version_list(db, svc.get_item(db, item_id, user))


@router.get("/evidence/{item_id}/records", response_model=EvidenceRecordPage)
def get_records(
    item_id: str,
    db: DB,
    user: CurrentUser,
    q: str | None = None,
    limit: int = Query(100, ge=1, le=1000),
    offset: int = Query(0, ge=0),
) -> EvidenceRecordPage:
    total, rows = svc.list_records(db, svc.get_item(db, item_id, user), q, limit, offset)
    return EvidenceRecordPage(total=total, items=[EvidenceRecordOut.model_validate(r) for r in rows])


@router.get("/evidence/{item_id}/file")
def download_evidence(item_id: str, db: DB, user: CurrentUser) -> FileResponse:
    item = svc.get_item(db, item_id, user)
    return FileResponse(custody.open_for_download(db, item, user), filename=item.original_filename, media_type=item.mime_type)


@router.get("/evidence/{item_id}/custody", response_model=CustodyOut)
def chain_of_custody(item_id: str, db: DB, user: CurrentUser) -> CustodyOut:
    """Read-only: custody events are written by the server as they happen and cannot be edited."""
    return custody.history(db, svc.get_item(db, item_id, user))


@router.post("/evidence/{item_id}/verify", response_model=CustodyOut)
def verify_integrity(item_id: str, db: DB, user: CurrentUser) -> CustodyOut:
    """Re-read the original and compare it with the hash recorded at upload. Changes nothing, so a viewer may do it."""
    item = svc.get_item(db, item_id, user)
    custody.verify(db, item, user)
    return custody.history(db, item)


# ---- video playback -------------------------------------------------------------


def _video(db, item_id: str, user: User) -> EvidenceItem:  # noqa: ANN001
    item = svc.get_item(db, item_id, user)
    if item.category != "video":
        raise NotFoundError("This evidence item is not a video.")
    return item


@router.post("/evidence/{item_id}/media-link", response_model=MediaLink)
def media_link(item_id: str, db: DB, user: CurrentUser, session: CurrentSession) -> MediaLink:
    """A short-lived link for the video player, which cannot send the sign-in header."""
    item = _video(db, item_id, user)
    custody.record_view(db, item, user)
    token, expires = create_media_token(user.id, item.id, session.session_id, user.session_version)
    return MediaLink(token=token, expires_at=expires)


def _linked_video(db, item_id: str, token: str) -> EvidenceItem:  # noqa: ANN001
    unauthorised = HTTPException(status.HTTP_401_UNAUTHORIZED, "This video link is not valid. Reopen the video.")
    try:
        media = decode_media_token(token, item_id)
    except TokenError as exc:
        raise unauthorised from exc
    user = db.get(User, media.user_id)
    if not user or not user.is_active or media.version != user.session_version or db.get(RevokedSession, media.session_id):
        raise unauthorised
    return _video(db, item_id, user)


@router.get("/evidence/{item_id}/media", include_in_schema=False)
def stream_video(item_id: str, token: str, db: DB) -> FileResponse:
    """Serve the stored video with HTTP range support, so the player can seek.

    The link token is checked like a sign-in: signed out, password changed or case access
    removed means no video, even before the link expires or while it is playing.
    """
    item = _linked_video(db, item_id, token)

    def allowed() -> bool:
        with get_sessionmaker()() as fresh:
            try:
                _linked_video(fresh, item_id, token)
            except (HTTPException, NotFoundError):
                return False
        return True

    return GuardedFileResponse(
        allowed,
        video_svc.playback_source(db, item),  # the original, or the playable copy made from an AVI/MKV original
        media_type="video/mp4",  # also right for MOV: browsers play H.264 QuickTime files given this type
        content_disposition_type="inline",
        filename=item.original_filename,
        headers={"Cache-Control": "private, no-store", "X-Content-Type-Options": "nosniff"},
    )


@router.get("/evidence/{item_id}/video-events", response_model=list[VideoEvent])
def video_events(item_id: str, db: DB, user: CurrentUser) -> list[VideoEvent]:
    """CCTV event records whose video_filename names this video."""
    item = _video(db, item_id, user)
    sources = {i.id: i.label for i in db.scalars(select(EvidenceItem).where(EvidenceItem.case_id == item.case_id))}
    out = []
    for r, offset in svc.linked_events(db, item):
        event_id = svc.raw_value(r, "event_id")
        out.append(
            VideoEvent(
                record_id=r.id,
                evidence_item_id=r.evidence_item_id,
                evidence_code=sources.get(r.evidence_item_id, ""),
                row_index=r.row_index,
                timestamp=r.timestamp,
                offset_seconds=offset,
                event_id=str(event_id) if event_id is not None else None,
                camera_id=r.device_id,
                location=r.location_label,
                description=r.description or r.event,
            )
        )
    return out


@router.get("/records/{record_id}", response_model=RecordWithSource)
def get_record(record_id: str, db: DB, user: CurrentUser) -> RecordWithSource:
    record = svc.get_record(db, record_id, user)
    return analysis.record_with_source(record, svc.get_item(db, record.evidence_item_id, user))


@router.post("/evidence/{item_id}/decision")
def review_evidence(item_id: str, data: EvidenceDecision, db: DB, user: CurrentUser) -> EvidenceItemDetail:
    return _out(db, svc.decide(db, item_id, user, data.approve, data.note), detail=True)


@router.get("/notifications")
def notifications(db: DB, user: CurrentUser) -> list[NotificationOut]:
    stmt = (
        select(EvidenceNotification, EvidenceItem.case_id)
        .join(EvidenceItem, EvidenceNotification.item_id == EvidenceItem.id)
        .join(CaseMember, (CaseMember.case_id == EvidenceItem.case_id) & (CaseMember.user_id == user.id))
        .where(
            EvidenceNotification.user_id == user.id,
            (CaseMember.role != "viewer") | (EvidenceItem.approval_status == "approved"),
            # Hide obsolete self-review prompts and requests after ownership changes.
            ~EvidenceNotification.message.startswith("Demo: review your submission "),
            (EvidenceItem.approval_status != "pending") | (CaseMember.role == "owner"),
        )
        .order_by(EvidenceNotification.created_at.desc()).limit(30)
    )
    result = [
        NotificationOut(id=n.id, item_id=n.item_id, case_id=case_id, message=n.message,
                        created_at=n.created_at, read_at=n.read_at)
        for n, case_id in db.execute(stmt)
    ]
    notices = select(StaffNotice).where(
        StaffNotice.user_id == user.id,
        StaffNotice.case_id.is_(None) | StaffNotice.case_id.in_(access.member_case_ids(user)),
    ).order_by(StaffNotice.created_at.desc()).limit(30)
    result.extend(NotificationOut(id=n.id, case_id=n.case_id, item_id=None, message=n.message,
                                  read_at=n.read_at, created_at=n.created_at) for n in db.scalars(notices))
    return sorted(result, key=lambda n: n.created_at, reverse=True)[:30]


@router.post("/notifications/{notification_id}/read", status_code=204)
def mark_read(notification_id: str, db: DB, user: CurrentUser) -> None:
    notice = db.scalar(select(EvidenceNotification).where(
        EvidenceNotification.id == notification_id, EvidenceNotification.user_id == user.id,
    ))
    if notice is None:
        notice = db.scalar(select(StaffNotice).where(StaffNotice.id == notification_id, StaffNotice.user_id == user.id))
    if notice is None:
        raise NotFoundError("Notification not found.")
    if notice.read_at is None:
        notice.read_at = utcnow()
        db.commit()
