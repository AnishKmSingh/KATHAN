"""Statement ingestion: direct text, TXT, PDF, audio and video.

The original file is preserved as uploaded; extracted text is stored separately
and can be reviewed/corrected by the investigator without touching the original.
"""

from datetime import date, datetime, timedelta, timezone
from typing import Any, BinaryIO

from pypdf import PdfReader
from pypdf.errors import PdfReadError
from sqlalchemy import func, select
from sqlalchemy.orm import Session, object_session

from app.ai import transcription
from app.core.config import get_settings
from app.core.errors import ConflictError, NotFoundError, ValidationFailed
from app.core.timeutil import get_zone
from app.db.base import utcnow
from app.models import Case, Claim, Location, Person, Statement, User
from app.schemas.statements import ClaimReview, ClaimUpdate, StatementUpdate
from app.services import access, audit, statement_language, storage

TEXT_EXT = {"txt"}
PDF_EXT = {"pdf"}
AUDIO_EXT = {"mp3", "wav", "m4a", "ogg", "flac", "aac", "mpga", "mpeg", "opus", "amr"}
VIDEO_EXT = {"mp4", "webm", "mov", "mkv"}
STATEMENT_EXT = TEXT_EXT | PDF_EXT | AUDIO_EXT | VIDEO_EXT


TITLE_MAX = 255


def get_statement(db: Session, statement_id: str, user: User, role: str = "viewer") -> Statement:
    statement = db.get(Statement, statement_id)
    if not statement:
        raise NotFoundError("Statement not found.")
    access.require(db, user, statement.case_id, role, not_found="Statement not found.")
    return statement


def list_statements(db: Session, case_id: str) -> list[Statement]:
    return list(db.scalars(select(Statement).where(Statement.case_id == case_id).order_by(Statement.created_at)))


def claim_counts(db: Session, case_id: str) -> dict[str, int]:
    rows = db.execute(
        select(Claim.statement_id, func.count(Claim.id))
        .where(Claim.case_id == case_id, Claim.review_status != "rejected")
        .group_by(Claim.statement_id)
    )
    return {sid: n for sid, n in rows}


def _check_person(db: Session, case: Case, person_id: str | None) -> None:
    if person_id:
        person = db.get(Person, person_id)
        if not person or person.case_id != case.id:
            raise ValidationFailed("The selected person does not belong to this case.")


def _decode_text(raw: bytes) -> str:
    for encoding in ("utf-8-sig", "utf-16"):
        try:
            return raw.decode(encoding)
        except UnicodeDecodeError:
            continue
    return raw.decode("latin-1")


def _pdf_text(path) -> str:  # noqa: ANN001
    try:
        reader = PdfReader(str(path))
        return "\n\n".join((page.extract_text() or "").strip() for page in reader.pages).strip()
    except (PdfReadError, ValueError, OSError) as exc:
        raise ValidationFailed(f"Could not read the PDF: {exc}") from exc


def create_statement(
    db: Session,
    case: Case,
    user: User | None,
    *,
    title: str,
    person_id: str | None,
    text: str | None,
    file: BinaryIO | None,
    filename: str | None,
    mime_type: str | None,
    statement_date: datetime | None,
    reference_date: date | None,
    language: str | None,
    is_synthetic: bool = False,
) -> Statement:
    _check_person(db, case, person_id)
    if not title.strip():
        raise ValidationFailed("A statement title is required.")
    if len(title.strip()) > TITLE_MAX:
        raise ValidationFailed(
            f"The statement title is too long ({len(title.strip())} characters; maximum {TITLE_MAX}). "
            "Use a short title, and put the statement itself in the text box or uploaded file."
        )
    if language and len(language) > 20:
        raise ValidationFailed("Language must be a short code such as 'en', 'hi' or 'ml-IN'.")
    statement_date = _check_dates(statement_date, reference_date)
    statement = Statement(
        case_id=case.id,
        person_id=person_id,
        title=title.strip(),
        statement_date=statement_date,
        reference_date=reference_date or case.incident_date,
        language=language,
        is_synthetic=is_synthetic,
        created_by_id=user.id if user else None,
    )

    if file is None or not filename:
        if not text or not text.strip():
            raise ValidationFailed("Provide statement text or upload a file.")
        statement.source_type = "text"
        statement.text = text.strip()
        statement.text_status = "manual"
    else:
        stored = storage.save_upload(file, filename, case.id, "statements", STATEMENT_EXT)
        statement.original_filename = stored.original_filename
        statement.stored_path = stored.relative_path
        statement.file_size = stored.size
        statement.sha256 = stored.sha256
        statement.mime_type = mime_type
        path = storage.absolute_path(stored.relative_path)
        if stored.extension in TEXT_EXT:
            statement.source_type = "txt"
            statement.text = _decode_text(path.read_bytes()).strip()
            statement.text_status = "extracted"
        elif stored.extension in PDF_EXT:
            statement.source_type = "pdf"
            statement.text = _pdf_text(path)
            statement.text_status = "extracted" if statement.text else "failed"
            if not statement.text:
                statement.extraction_error = "No text layer found in the PDF (scanned image?). Enter the text manually."

        else:
            statement.source_type = "audio" if stored.extension in AUDIO_EXT else "video"
            if get_settings().stt_active_provider != "sarvam":
                _run_transcription(statement, language)

    background = statement_language.prepare_new(statement, language)
    db.add(statement)
    db.flush()
    statement_language.after_text_saved(db, statement, user)
    audit.record(
        db,
        action="statement.added",
        summary=f"Added statement '{statement.title}' ({statement.source_type})",
        user=user,
        case_id=case.id,
        entity_type="statement",
        entity_id=statement.id,
        details={
            "source_type": statement.source_type,
            "original_filename": statement.original_filename,
            "sha256": statement.sha256,
            "transcription_status": statement.transcription_status,
            "language": statement.language,
            "language_source": statement.language_source,
        },
    )
    db.commit()
    if background:
        statement_language.spawn(statement.id)
    db.refresh(statement)
    return statement


def _run_transcription(statement: Statement, language: str | None) -> None:
    settings = get_settings()
    if not settings.stt_configured:
        statement.transcription_status = "unavailable"
        statement.text_status = "pending"
        statement.transcription_error = (
            "No speech-to-text provider is configured. The original recording is preserved; "
            "enter the transcript manually or configure STT_PROVIDER=openai."
        )
        return
    try:
        result = transcription.transcribe(storage.absolute_path(statement.stored_path or ""), language)
    except Exception as exc:  # noqa: BLE001
        statement.transcription_status = "failed"
        statement.text_status = "pending"
        statement.transcription_error = str(exc)[:1000]
        return
    if (db := object_session(statement)) and statement.id:
        db.refresh(statement, ["text"])  # transcription takes a while: someone may have typed a transcript meanwhile
        if statement.text:
            raise ConflictError("A transcript was entered while the recording was being transcribed. It was kept.")
    statement.text = result.text
    statement.transcript_segments = result.segments
    statement.language = result.language or language
    statement.transcription_status = "completed"
    statement.transcription_provider = result.provider
    statement.transcription_error = None
    statement.text_status = "transcribed"


def retry_transcription(db: Session, statement: Statement, user: User) -> Statement:
    if statement.source_type not in {"audio", "video"}:
        raise ValidationFailed("Only audio or video statements can be transcribed.")
    if statement.text:
        # Never replace text an investigator may have corrected, or that claims already quote.
        raise ValidationFailed("This recording already has a transcript. Use Review text to correct it.")
    if get_settings().stt_active_provider == "sarvam":
        return statement_language.request_transcription(db, statement, user)
    _run_transcription(statement, statement.language)
    audit.record(
        db,
        action="statement.transcription",
        summary=f"Transcription attempt for '{statement.title}': {statement.transcription_status}",
        user=user,
        case_id=statement.case_id,
        entity_type="statement",
        entity_id=statement.id,
    )
    db.commit()
    return statement


def _check_dates(statement_date: datetime | None, reference_date: date | None) -> datetime | None:
    """Dates cannot lie in the future. A date-time without a zone is taken as UTC."""
    now = utcnow()
    if statement_date is not None:
        if statement_date.tzinfo is None:
            statement_date = statement_date.replace(tzinfo=timezone.utc)
        if statement_date > now + timedelta(minutes=5):
            raise ValidationFailed("The date the statement was recorded cannot be in the future.")
    if reference_date is not None and reference_date > (now + timedelta(days=1)).date():
        raise ValidationFailed("The date of the events cannot be in the future.")
    if statement_date and reference_date and reference_date > (statement_date + timedelta(days=1)).date():
        raise ValidationFailed("The events cannot be after the date the statement was recorded.")
    return statement_date


# Fields whose old and new values are kept in the audit log when corrected.
_AUDITED_FIELDS = ("title", "person_id", "statement_date", "reference_date", "language")


def _audit_value(db: Session, key: str, value: Any) -> Any:
    if value is None:
        return None
    if key == "person_id":
        person = db.get(Person, value)
        return person.name if person else value
    return value.isoformat() if isinstance(value, date | datetime) else value


def update_statement(db: Session, statement: Statement, data: StatementUpdate, user: User) -> Statement:
    changes = data.model_dump(exclude_unset=True)
    case = db.get(Case, statement.case_id)
    if "title" in changes:
        if changes["title"] is None or not changes["title"].strip():
            raise ValidationFailed("A statement title is required.")
        changes["title"] = changes["title"].strip()
    if "person_id" in changes and case:
        _check_person(db, case, changes["person_id"])
    if "statement_date" in changes or "reference_date" in changes:
        changes["statement_date"] = _check_dates(
            changes.get("statement_date", statement.statement_date),
            changes.get("reference_date", statement.reference_date),
        )
        if "statement_date" not in data.model_fields_set:
            changes.pop("statement_date")
    # Keep only fields that really change, with their old and new values for the audit log.
    corrected = {
        k: {"before": _audit_value(db, k, getattr(statement, k)), "after": _audit_value(db, k, changes[k])}
        for k in _AUDITED_FIELDS
        if k in changes and changes[k] != getattr(statement, k)
    }
    for k in _AUDITED_FIELDS:
        if k in changes and k not in corrected:
            changes.pop(k)
    old_text = statement.text
    reviewed_now = bool(changes.get("text_reviewed")) and not statement.text_reviewed
    if "text" in changes and changes["text"] is not None and changes["text"].strip() != statement.text:
        if statement.transcription_status == "processing" or statement.translation_status == "processing":
            raise ConflictError("The statement is being transcribed or translated. Wait until it has finished.")
        statement.text = changes.pop("text").strip()
        if statement.text_status in {"pending", "failed"}:
            statement.text_status = "manual"
        statement.text_reviewed = True
        changes["text"] = "(edited)"
    else:
        changes.pop("text", None)
    for key, value in changes.items():
        if key != "text":
            setattr(statement, key, value)
    if "language" in corrected:
        statement.language_source = "manual" if statement.language else None
        statement.language_confidence = None
    translate_now = statement_language.original_updated(
        db, statement, user, old_text=old_text, text_changed=changes.get("text") == "(edited)", reviewed_now=reviewed_now
    )
    audit.record(
        db,
        action="statement.updated",
        summary=f"Updated statement '{statement.title}' ({', '.join(changes) or 'no changes'})",
        user=user,
        case_id=statement.case_id,
        entity_type="statement",
        entity_id=statement.id,
        details={"changes": corrected} if corrected else None,
    )
    db.commit()
    if translate_now:
        statement_language.spawn(statement.id)
    db.refresh(statement)
    return statement


# ---- claims ----------------------------------------------------------------


def get_claim(db: Session, claim_id: str, user: User, role: str = "viewer") -> Claim:
    claim = db.get(Claim, claim_id)
    if not claim:
        raise NotFoundError("Claim not found.")
    access.require(db, user, claim.case_id, role, not_found="Claim not found.")
    return claim


def list_claims(db: Session, case_id: str) -> list[Claim]:
    return list(
        db.scalars(
            select(Claim)
            .join(Statement, Statement.id == Claim.statement_id)
            .where(Claim.case_id == case_id)
            .order_by(Statement.created_at, Claim.sequence)
        )
    )


def _to_minute(value: datetime | None) -> datetime | None:
    return value.replace(second=0, microsecond=0) if value else None


def update_claim(db: Session, claim: Claim, data: ClaimUpdate, user: User) -> Claim:
    # The form always sends the times (to the minute). Unchanged ones are not edits: an inferred time stays inferred.
    case = db.get(Case, claim.case_id)
    assert case
    _check_person(db, case, data.counterpart_person_id)
    if data.location_id:
        location = db.get(Location, data.location_id)
        if not location or location.case_id != case.id:
            raise ValidationFailed("The selected place does not belong to this case.")
    changes = {
        k: v
        for k, v in data.model_dump(exclude_unset=True).items()
        if k not in {"time_start", "time_end"} or _to_minute(v) != _to_minute(getattr(claim, k))
    }
    before = {k: str(getattr(claim, k)) for k in changes}
    for key, value in changes.items():
        setattr(claim, key, value)
    if {"time_start", "time_end"} & changes.keys():
        claim.inferred_fields = [f for f in claim.inferred_fields if f not in {"time_start", "time_end"}]
        if claim.time_start is not None:
            tz = get_zone(case.timezone)
            claim.claim_date = claim.time_start.astimezone(tz).date()
    claim.review_status = "edited"
    claim.reviewed_by_id = user.id
    claim.reviewed_at = datetime.now().astimezone()
    audit.record(
        db,
        action="claim.edited",
        summary=f"Edited claim {claim.claim_code} ({', '.join(changes)})",
        user=user,
        case_id=claim.case_id,
        entity_type="claim",
        entity_id=claim.id,
        details={"before": before, "after": {k: str(v) for k, v in changes.items()}},
    )
    db.commit()
    db.refresh(claim)
    return claim


def review_claim(db: Session, claim: Claim, data: ClaimReview, user: User) -> Claim:
    claim.review_status = {"accept": "accepted", "reject": "rejected", "reset": "pending"}[data.decision]
    claim.reviewed_by_id = user.id if data.decision != "reset" else None
    claim.reviewed_at = datetime.now().astimezone() if data.decision != "reset" else None
    audit.record(
        db,
        action=f"claim.{claim.review_status}",
        summary=f"Claim {claim.claim_code} marked {claim.review_status}",
        user=user,
        case_id=claim.case_id,
        entity_type="claim",
        entity_id=claim.id,
    )
    db.commit()
    db.refresh(claim)
    return claim
