from datetime import date, datetime

from fastapi import APIRouter, File, Form, Query, UploadFile, status
from fastapi.responses import FileResponse

from app.ai import sarvam
from app.ai.extraction import METHOD_LABELS, run_extraction
from app.api.deps import DB, CurrentUser, EditorCase, ViewCase
from app.core.errors import NotFoundError
from app.models import Person, User
from app.schemas.statements import (
    ClaimOut,
    ClaimReview,
    ClaimUpdate,
    ExtractionResult,
    IntegrityResult,
    LanguageOption,
    StatementDetail,
    StatementSummary,
    StatementUpdate,
    StatementVersionOut,
    TranslateRequest,
    TranslationReview,
)
from app.services import statement_language as lang
from app.services import statements as svc
from app.services import storage

router = APIRouter(tags=["statements & claims"])


def _summary(db, st, counts: dict[str, int] | None = None) -> StatementSummary:  # noqa: ANN001
    out = StatementSummary.model_validate(st)
    person = db.get(Person, st.person_id) if st.person_id else None
    out.person_name = person.name if person else None
    out.claim_count = (counts or svc.claim_counts(db, st.case_id)).get(st.id, 0)
    return out


def _user_name(db, user_id: str | None) -> str | None:  # noqa: ANN001
    user = db.get(User, user_id) if user_id else None
    return user.full_name if user else None


def _translation_label(st) -> str | None:  # noqa: ANN001
    if not st.translation_text:
        return None
    if st.translation_reviewed:
        return "Reviewed by an investigator – not a certified translation"
    if (st.translation_provider or "").startswith("sarvam"):
        return lang.MACHINE_LABEL
    return "Translation – Pending Investigator Review"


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
        language_name=sarvam.language_name(st.language),
        language_confidence=st.language_confidence,
        transcribed_at=st.transcribed_at,
        text_reviewed_at=st.text_reviewed_at,
        text_reviewed_by=_user_name(db, st.text_reviewed_by_id),
        translation_text=st.translation_text or "",
        translation_provider=st.translation_provider,
        translation_error=st.translation_error,
        translated_at=st.translated_at,
        translation_label=_translation_label(st),
        translation_outdated=lang.translation_outdated(st),
        translation_reviewed_at=st.translation_reviewed_at,
        translation_reviewed_by=_user_name(db, st.translation_reviewed_by_id),
        processing=st.transcription_status == "processing" or st.translation_status in {"pending", "processing"},
        text_warning=lang.pdf_text_warning(st.text) if st.source_type == "pdf" and st.text else None,
    )


@router.get("/statements/languages", response_model=list[LanguageOption])
def statement_languages(user: CurrentUser) -> list[LanguageOption]:
    """Languages KATHAN can transcribe and translate with Sarvam (speech-to-text and sarvam-translate:v1)."""
    return [LanguageOption(code=code, name=name) for code, name in sarvam.LANGUAGES.items()]


@router.get("/cases/{case_id}/statements", response_model=list[StatementSummary])
def list_statements(case: ViewCase, db: DB) -> list[StatementSummary]:
    counts = svc.claim_counts(db, case.id)
    return [_summary(db, s, counts) for s in svc.list_statements(db, case.id)]


@router.post("/cases/{case_id}/statements", response_model=StatementDetail, status_code=status.HTTP_201_CREATED)
def add_statement(
    case: EditorCase,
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
def get_statement(statement_id: str, db: DB, user: CurrentUser) -> StatementDetail:
    return _detail(db, svc.get_statement(db, statement_id, user))


@router.patch("/statements/{statement_id}", response_model=StatementDetail)
def update_statement(statement_id: str, data: StatementUpdate, db: DB, user: CurrentUser) -> StatementDetail:
    return _detail(db, svc.update_statement(db, svc.get_statement(db, statement_id, user, "editor"), data, user))


@router.get("/statements/{statement_id}/file")
def download_statement_file(statement_id: str, db: DB, user: CurrentUser) -> FileResponse:
    st = svc.get_statement(db, statement_id, user)
    if not st.stored_path:
        raise NotFoundError("This statement was entered as text and has no original file.")
    return FileResponse(storage.absolute_path(st.stored_path), filename=st.original_filename, media_type=st.mime_type)


@router.post("/statements/{statement_id}/transcribe", response_model=StatementDetail)
def transcribe(statement_id: str, db: DB, user: CurrentUser) -> StatementDetail:
    return _detail(db, svc.retry_transcription(db, svc.get_statement(db, statement_id, user, "editor"), user))


@router.post("/statements/{statement_id}/translate", response_model=StatementDetail)
def translate(statement_id: str, data: TranslateRequest, db: DB, user: CurrentUser) -> StatementDetail:
    st = svc.get_statement(db, statement_id, user, "editor")
    return _detail(db, lang.request_translation(db, st, user, language=data.language, replace_reviewed=data.replace_reviewed))


@router.patch("/statements/{statement_id}/translation", response_model=StatementDetail)
def review_translation(statement_id: str, data: TranslationReview, db: DB, user: CurrentUser) -> StatementDetail:
    st = svc.get_statement(db, statement_id, user, "editor")
    return _detail(db, lang.review_translation(db, st, user, text=data.text, reviewed=data.reviewed, note=data.note))


@router.get("/statements/{statement_id}/versions", response_model=list[StatementVersionOut])
def statement_versions(statement_id: str, db: DB, user: CurrentUser) -> list[StatementVersionOut]:
    st = svc.get_statement(db, statement_id, user)
    out = []
    for v in lang.list_versions(db, st.id):
        item = StatementVersionOut.model_validate(v)
        item.created_by = _user_name(db, v.created_by_id)
        out.append(item)
    return out


@router.post("/statements/{statement_id}/verify-original", response_model=IntegrityResult)
def verify_original(statement_id: str, db: DB, user: CurrentUser) -> IntegrityResult:
    st = svc.get_statement(db, statement_id, user)
    return IntegrityResult(**lang.verify_original(db, st, user))


@router.post("/statements/{statement_id}/extract-claims", response_model=ExtractionResult)
def extract_claims(
    statement_id: str, db: DB, user: CurrentUser, use_fallback: bool = Query(False)
) -> ExtractionResult:
    st = svc.get_statement(db, statement_id, user, "editor")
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
def list_claims(case: ViewCase, db: DB) -> list[ClaimOut]:
    return [ClaimOut.model_validate(c) for c in svc.list_claims(db, case.id)]


@router.patch("/claims/{claim_id}", response_model=ClaimOut)
def update_claim(claim_id: str, data: ClaimUpdate, db: DB, user: CurrentUser) -> ClaimOut:
    claim = svc.get_claim(db, claim_id, user, "editor")
    return ClaimOut.model_validate(svc.update_claim(db, claim, data, user))


@router.post("/claims/{claim_id}/review", response_model=ClaimOut)
def review_claim(claim_id: str, data: ClaimReview, db: DB, user: CurrentUser) -> ClaimOut:
    return ClaimOut.model_validate(svc.review_claim(db, svc.get_claim(db, claim_id, user, "editor"), data, user))
