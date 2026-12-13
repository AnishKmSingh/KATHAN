from fastapi import APIRouter, File, Form, Query, UploadFile, status
from fastapi.responses import FileResponse

from app.api.deps import DB, AnalystCase, CurrentUser, ViewCase
from app.models import Case, User
from app.schemas.evidence import EvidenceItemDetail, EvidenceItemOut, EvidenceRecordOut, EvidenceRecordPage, RecordWithSource
from app.services import analysis
from app.services import evidence as svc
from app.services import storage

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
    )
    return _out(db, item, detail=True)


@router.get("/evidence/{item_id}", response_model=EvidenceItemDetail)
def get_evidence(item_id: str, db: DB, user: CurrentUser) -> EvidenceItemDetail:
    return _out(db, svc.get_item(db, item_id, user), detail=True)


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
    return FileResponse(storage.absolute_path(item.stored_path), filename=item.original_filename, media_type=item.mime_type)


@router.get("/records/{record_id}", response_model=RecordWithSource)
def get_record(record_id: str, db: DB, user: CurrentUser) -> RecordWithSource:
    record = svc.get_record(db, record_id, user)
    return analysis.record_with_source(record, svc.get_item(db, record.evidence_item_id, user))
