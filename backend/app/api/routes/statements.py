from datetime import date, datetime

from fastapi import APIRouter, File, Form, Query, UploadFile, status
from fastapi.responses import FileResponse

from app.ai.extraction import METHOD_LABELS, run_extraction
from app.api.deps import DB, CaseDep, CurrentUser
from app.core.errors import NotFoundError
from app.models import Person
from app.schemas.statements import (
    ClaimOut,
    ClaimReview,
    ClaimUpdate,
    ExtractionResult,
    StatementDetail,
    StatementSummary,
    StatementUpdate,
)
from app.services import cases as case_service
from app.services import statements as svc
from app.services import storage

router = APIRouter(tags=["statements & claims"])


def _summary(db, st, counts: dict[str, int] | None = None) -> StatementSummary:  # noqa: ANN001
    out = StatementSummary.model_validate(st)
    person = db.get(Person, st.person_id) if st.person_id else None
    out.person_name = person.name if person else None
    out.claim_count = (counts or svc.claim_counts(db, st.case_id)).get(st.id, 0)
    return out


def _detail(db, st) -> StatementDetail:  # noqa: ANN001
    base = _summary(db, st).model_dump()
    return StatementDetail(
        **base,
        text=st.text,
        mime_type=st.mime_type,
        transcription_error=st.transcription_error,
        transcript_segments=st.transcript_segments or [],
        extraction_error=st.extraction_error,
        claims=[ClaimOut.model_validate(c) for c in st.claims],
    )


@router.get("/cases/{case_id}/statements", response_model=list[StatementSummary])
def list_statements(case: CaseDep, db: DB) -> list[StatementSummary]:
    counts = svc.claim_counts(db, case.id)
    return [_summary(db, s, counts) for s in svc.list_statements(db, case.id)]


@router.post("/cases/{case_id}/statements", response_model=StatementDetail, status_code=status.HTTP_201_CREATED)
def add_statement(
    case: CaseDep,
    db: DB,
    user: CurrentUser,
    title: str = Form(...),
    person_id: str | None = Form(None),
    text: str | None = Form(None),
    statement_date: datetime | None = Form(None),
    reference_date: date | None = Form(None),
    language: str | None = Form(None),
    file: UploadFile | None = File(None),
) -> StatementDetail:
    st = svc.create_statement(
        db,
        case,
        user,
        title=title,
        person_id=person_id or None,
        text=text,
        file=file.file if file else None,
        filename=file.filename if file else None,
        mime_type=file.content_type if file else None,
        statement_date=statement_date,
        reference_date=reference_date,
        language=language or None,
    )
    return _detail(db, st)


@router.get("/statements/{statement_id}", response_model=StatementDetail)
def get_statement(statement_id: str, db: DB, _user: CurrentUser) -> StatementDetail:
    return _detail(db, svc.get_statement(db, statement_id))


@router.patch("/statements/{statement_id}", response_model=StatementDetail)
def update_statement(statement_id: str, data: StatementUpdate, db: DB, user: CurrentUser) -> StatementDetail:
    return _detail(db, svc.update_statement(db, svc.get_statement(db, statement_id), data, user))


@router.get("/statements/{statement_id}/file")
def download_statement_file(statement_id: str, db: DB, _user: CurrentUser) -> FileResponse:
    st = svc.get_statement(db, statement_id)
    if not st.stored_path:
        raise NotFoundError("This statement was entered as text and has no original file.")
    return FileResponse(storage.absolute_path(st.stored_path), filename=st.original_filename, media_type=st.mime_type)


@router.post("/statements/{statement_id}/transcribe", response_model=StatementDetail)
def transcribe(statement_id: str, db: DB, user: CurrentUser) -> StatementDetail:
    return _detail(db, svc.retry_transcription(db, svc.get_statement(db, statement_id), user))


@router.post("/statements/{statement_id}/extract-claims", response_model=ExtractionResult)
def extract_claims(
    statement_id: str, db: DB, user: CurrentUser, use_fallback: bool = Query(False)
) -> ExtractionResult:
    st = svc.get_statement(db, statement_id)
    method, claims, warnings = run_extraction(db, st, user, force_fallback=use_fallback)
    return ExtractionResult(
        statement_id=st.id,
        method=method,
        method_label=METHOD_LABELS.get(method, method),
        claims_created=len(claims),
        warnings=warnings,
        claims=[ClaimOut.model_validate(c) for c in claims],
    )


@router.get("/cases/{case_id}/claims", response_model=list[ClaimOut])
def list_claims(case: CaseDep, db: DB) -> list[ClaimOut]:
    return [ClaimOut.model_validate(c) for c in svc.list_claims(db, case.id)]


@router.patch("/claims/{claim_id}", response_model=ClaimOut)
def update_claim(claim_id: str, data: ClaimUpdate, db: DB, user: CurrentUser) -> ClaimOut:
    claim = svc.get_claim(db, claim_id)
    if data.counterpart_person_id:
        case_service.get_person(db, data.counterpart_person_id)
    return ClaimOut.model_validate(svc.update_claim(db, claim, data, user))


@router.post("/claims/{claim_id}/review", response_model=ClaimOut)
def review_claim(claim_id: str, data: ClaimReview, db: DB, user: CurrentUser) -> ClaimOut:
    return ClaimOut.model_validate(svc.review_claim(db, svc.get_claim(db, claim_id), data, user))
