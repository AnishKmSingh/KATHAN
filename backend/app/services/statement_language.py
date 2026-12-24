"""Indian-language statements: Sarvam speech-to-text, English translation, investigator review and edit history.

* The original file is never touched: transcription and translation read it, and their output is stored as text.
* Every text that ever stood as the original-language text or the English translation is kept as a numbered
  `StatementVersion`: the machine output, each investigator correction and each review.
* A machine translation is labelled as such until an investigator reviews it. It is never a certified translation.
* Sarvam work runs in a background thread with its own database session, so a long recording does not hold up the
  request. The investigator's page polls the statement until it is done. If the server restarts during a long
  recording, "Check transcription again" picks the Sarvam batch job up where it was.
"""

import hashlib
import logging
import re
import tempfile
import threading
import unicodedata
from collections.abc import Callable
from pathlib import Path

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.ai import sarvam
from app.core.config import get_settings
from app.core.errors import ConflictError, ValidationFailed
from app.db.base import utcnow
from app.db.session import get_sessionmaker
from app.models import Statement, StatementVersion, User
from app.services import audit, storage

log = logging.getLogger(__name__)

MACHINE_LABEL = "AI-generated translation – Pending Investigator Review"
RECORDINGS = {"audio", "video"}
WORKING = {"processing"}

_running: set[str] = set()
_lock = threading.Lock()


def sha256_text(text: str) -> str:
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


# ---- edit history ------------------------------------------------------------------------------------


def _origin_of_original(st: Statement) -> str:
    if st.text_status == "transcribed":
        return f"machine:{st.transcription_provider or 'speech-to-text'}"
    if st.text_status == "extracted":
        return f"extracted:{st.source_type}"
    return "typed" if st.source_type == "text" else "investigator"


def add_version(
    db: Session, st: Statement, kind: str, text: str, origin: str, user: User | None = None, *,
    reviewed: bool = False, note: str | None = None, source_sha256: str | None = None,
) -> StatementVersion:
    number = (db.scalar(select(func.max(StatementVersion.version)).where(StatementVersion.statement_id == st.id, StatementVersion.kind == kind)) or 0) + 1
    version = StatementVersion(
        case_id=st.case_id, statement_id=st.id, kind=kind, version=number, text=text, text_sha256=sha256_text(text),
        language=st.language if kind == "original" else sarvam.ENGLISH, origin=origin, reviewed=reviewed,
        source_sha256=source_sha256, note=note, created_by_id=user.id if user else None,
    )
    db.add(version)
    db.flush()
    return version


def ensure_baseline(db: Session, st: Statement, kind: str = "original") -> None:
    """Statements from before edit history keep their current text as version 1 before anything changes it."""
    text = st.text if kind == "original" else st.translation_text
    if not text:
        return
    exists = db.scalar(select(StatementVersion.id).where(StatementVersion.statement_id == st.id, StatementVersion.kind == kind).limit(1))
    if exists:
        return
    if kind == "original":
        add_version(db, st, kind, text, _origin_of_original(st), reviewed=False)
    else:
        add_version(db, st, kind, text, f"machine:{st.translation_provider or 'translation'}", source_sha256=st.translation_source_sha256)


def list_versions(db: Session, statement_id: str) -> list[StatementVersion]:
    return list(db.scalars(select(StatementVersion).where(StatementVersion.statement_id == statement_id).order_by(StatementVersion.kind, StatementVersion.version)))


def translation_outdated(st: Statement) -> bool:
    """The original text was changed after it was translated."""
    return bool(st.translation_text and st.translation_source_sha256 and st.text and st.translation_source_sha256 != sha256_text(st.text))


# ---- PDFs whose text layer is in visual order --------------------------------------------------------

PDF_ORDER_WARNING = (
    "This PDF's text layer stores Indian-script text in display order, so the extracted text has misplaced or "
    "missing vowel signs ({share}% of words start with a vowel sign). Compare it with the original document and "
    "correct it (or type it) before relying on it. Translation waits until the text has been checked."
)


def broken_indic_share(text: str) -> float:
    """Share of Indian-script words that start with a combining vowel sign: impossible in correctly encoded text.

    Real typed statements score about 0; PDFs whose text was stored in display order score far higher."""
    words = [w for w in re.findall(r"\S+", text) if any("\u0900" <= c <= "\u0dff" for c in w)]
    if len(words) < 3:
        return 0.0
    broken = sum(1 for w in words if unicodedata.category(w[0]) in {"Mn", "Mc"})
    return broken / len(words)


def pdf_text_warning(text: str) -> str | None:
    share = broken_indic_share(text)
    return PDF_ORDER_WARNING.format(share=round(share * 100)) if share > 0.02 else None


# ---- at creation -------------------------------------------------------------------------------------


def prepare_new(st: Statement, language: str | None) -> bool:
    """Set the language and the work to do for a new statement. Returns True if background work must start."""
    settings = get_settings()
    chosen = sarvam.normalise_language(language)
    if settings.sarvam_configured:
        st.language = chosen
        st.language_source = "manual" if chosen else None
    elif chosen:
        st.language_source = "manual"
    if st.source_type in RECORDINGS and settings.sarvam_configured:
        st.transcription_status = "processing"
        st.text_status = "pending"
        st.translation_status = "pending"
        return True
    if st.source_type == "pdf" and st.text and pdf_text_warning(st.text):
        st.translation_status = "on_hold"
        st.translation_error = "The text extracted from this PDF must be checked first (see the warning on the Original Statement tab)."
        return False
    return _plan_translation(st)


def _plan_translation(st: Statement) -> bool:
    if not st.text:
        st.translation_status = "not_applicable"
        return False
    if sarvam.is_english(st.language):
        st.translation_status = "not_needed"
        return False
    if not get_settings().sarvam_configured:
        st.translation_status = "unavailable" if st.language else "not_applicable"
        st.translation_error = "Translation is not configured (SARVAM_API_KEY is not set)." if st.language else None
        return False
    st.translation_status = "pending"
    st.translation_error = None
    return True


def after_text_saved(db: Session, st: Statement, user: User | None) -> None:
    """Record the first original text of a new statement in the edit history."""
    if st.text:
        add_version(db, st, "original", st.text, _origin_of_original(st), user if st.text_status in {"manual"} else None)


# ---- investigator review -----------------------------------------------------------------------------


def original_updated(db: Session, st: Statement, user: User, *, old_text: str, text_changed: bool, reviewed_now: bool) -> bool:
    """Called by the statement update: keep the edit history and who reviewed the text.

    Returns True when a translation should now start (the first text of a statement that had none)."""
    if text_changed:
        if old_text and not db.scalar(select(StatementVersion.id).where(StatementVersion.statement_id == st.id, StatementVersion.kind == "original").limit(1)):
            tmp = st.text
            st.text = old_text
            ensure_baseline(db, st, "original")
            st.text = tmp
        add_version(db, st, "original", st.text, "investigator", user, reviewed=True, note="Corrected by investigator")
    elif reviewed_now and st.text:
        ensure_baseline(db, st, "original")
        add_version(db, st, "original", st.text, "investigator", user, reviewed=True, note="Checked against the original, no change")
    if text_changed or reviewed_now:
        st.text_reviewed_by_id = user.id
        st.text_reviewed_at = utcnow()
    if (text_changed or reviewed_now) and st.translation_status == "on_hold":
        return _plan_translation(st)
    if text_changed and not old_text and st.translation_status in {"not_applicable", "unavailable"}:
        return _plan_translation(st)
    return False


def review_translation(db: Session, st: Statement, user: User, *, text: str | None, reviewed: bool, note: str | None) -> Statement:
    if not st.translation_text and not (text and text.strip()):
        raise ValidationFailed("There is no English translation to review yet.")
    if st.translation_status == "processing":
        raise ConflictError("The statement is being translated. Wait until it has finished.")
    ensure_baseline(db, st, "translation")
    new_text = text.strip() if text is not None else st.translation_text
    if not new_text:
        raise ValidationFailed("The English translation cannot be empty.")
    changed = new_text != st.translation_text
    if not changed and not reviewed:
        raise ValidationFailed("Nothing to save: the translation is unchanged and not marked as reviewed.")
    st.translation_text = new_text
    if changed and not st.translation_source_sha256:
        st.translation_source_sha256 = sha256_text(st.text) if st.text else None
    if st.translation_status != "completed":
        st.translation_status = "completed"
        st.translation_error = None
    st.translation_reviewed = reviewed
    st.translation_reviewed_by_id = user.id if reviewed else None
    st.translation_reviewed_at = utcnow() if reviewed else None
    add_version(
        db, st, "translation", new_text, "investigator", user, reviewed=reviewed,
        note=(note or "").strip()[:500] or ("Corrected by investigator" if changed else "Reviewed by investigator, no change"),
        source_sha256=st.translation_source_sha256,
    )
    audit.record(
        db, action="statement.translation_reviewed" if reviewed else "statement.translation_edited",
        summary=f"{'Reviewed' if reviewed else 'Edited'} the English translation of '{st.title}'{' (corrected)' if changed else ''}",
        user=user, case_id=st.case_id, entity_type="statement", entity_id=st.id,
        details={"changed": changed, "reviewed": reviewed, "text_sha256": sha256_text(new_text)},
    )
    db.commit()
    db.refresh(st)
    return st


# ---- starting Sarvam work ----------------------------------------------------------------------------


def _spawn(statement_id: str) -> None:
    threading.Thread(target=process, args=(statement_id,), name=f"sarvam-{statement_id[:8]}", daemon=True).start()


# Tests replace this with a direct call.
spawn: Callable[[str], None] = _spawn


def is_running(statement_id: str) -> bool:
    with _lock:
        return statement_id in _running


def request_translation(db: Session, st: Statement, user: User, *, language: str | None, replace_reviewed: bool) -> Statement:
    if not get_settings().sarvam_configured:
        raise ValidationFailed("Translation is not configured: set SARVAM_API_KEY in the backend .env file.")
    if not st.text:
        raise ValidationFailed("There is no original-language text to translate yet.")
    if st.translation_status == "processing" or is_running(st.id):
        raise ConflictError("This statement is already being processed.")
    if st.translation_reviewed and not replace_reviewed:
        raise ConflictError("The current translation was reviewed by an investigator. Confirm that a new machine translation should replace it.")
    if language:
        chosen = sarvam.normalise_language(language)
        if chosen not in sarvam.LANGUAGES:
            raise ValidationFailed("Choose one of the listed languages.")
        if chosen != st.language:
            audit.record(db, action="statement.updated", summary=f"Updated statement '{st.title}' (language)", user=user, case_id=st.case_id,
                         entity_type="statement", entity_id=st.id, details={"changes": {"language": {"before": st.language, "after": chosen}}})
        st.language, st.language_source, st.language_confidence = chosen, "manual", None
    if sarvam.is_english(st.language):
        raise ValidationFailed("The statement is marked as English, so it needs no translation.")
    st.translation_status = "processing"
    st.translation_error = None
    audit.record(db, action="statement.translation_requested", summary=f"Requested an English translation of '{st.title}'", user=user,
                 case_id=st.case_id, entity_type="statement", entity_id=st.id, details={"language": st.language})
    db.commit()
    spawn(st.id)
    db.refresh(st)
    return st


def request_transcription(db: Session, st: Statement, user: User) -> Statement:
    if st.text:
        raise ValidationFailed("This recording already has a transcript. Use Review text to correct it.")
    if is_running(st.id):
        raise ConflictError("This recording is already being transcribed.")
    st.transcription_status = "processing"
    st.transcription_error = None
    st.translation_status = "pending"
    audit.record(db, action="statement.transcription", summary=f"Transcription requested for '{st.title}'" + (" (checking the running Sarvam job)" if st.stt_job_id else ""),
                 user=user, case_id=st.case_id, entity_type="statement", entity_id=st.id)
    db.commit()
    spawn(st.id)
    db.refresh(st)
    return st


# ---- the background work -----------------------------------------------------------------------------


def process(statement_id: str) -> None:
    """Transcribe (recordings) and translate one statement. Never raises: failures are stored on the statement."""
    with _lock:
        if statement_id in _running:
            return
        _running.add(statement_id)
    try:
        with get_sessionmaker()() as db:
            st = db.get(Statement, statement_id)
            if st is None:
                return
            if st.source_type in RECORDINGS and st.transcription_status == "processing":
                if not _transcribe(db, st):
                    return
            if st.translation_status in {"pending", "processing"}:
                _translate(db, st)
    except Exception:  # noqa: BLE001
        log.exception("Statement processing failed for %s", statement_id)
        _mark_crashed(statement_id)
    finally:
        with _lock:
            _running.discard(statement_id)


def _mark_crashed(statement_id: str) -> None:
    try:
        with get_sessionmaker()() as db:
            st = db.get(Statement, statement_id)
            if st is None:
                return
            if st.transcription_status == "processing":
                st.transcription_status, st.transcription_error = "failed", "Processing stopped with an internal error. Try again."
            if st.translation_status in {"pending", "processing"}:
                st.translation_status, st.translation_error = "failed", "Processing stopped with an internal error. Try again."
            db.commit()
    except Exception:  # noqa: BLE001
        log.exception("Could not record the failure of statement %s", statement_id)


def _transcribe(db: Session, st: Statement) -> bool:
    path = storage.absolute_path(st.stored_path or "")
    prepared: sarvam.PreparedAudio | None = None
    route = "batch (resumed)"
    try:
        if st.stt_job_id:
            result = sarvam.wait_for_batch(st.stt_job_id)
        else:
            with tempfile.TemporaryDirectory(prefix="kathan-stt-") as tmp:
                prepared = sarvam.prepare_audio(path, Path(tmp))  # the original file is only read
                route = "rest"
                try:
                    if prepared.seconds > sarvam.REST_MAX_SECONDS - 0.5:  # measured, with a margin
                        raise sarvam.RecordingTooLong("longer than 30 seconds")
                    result = sarvam.transcribe_short(prepared.path, st.language)
                except sarvam.RecordingTooLong:
                    route = "batch"
                    job = sarvam.start_batch(prepared.path, st.language)
                    st.stt_job_id = job.job_id
                    db.commit()  # if the server restarts now, the job can still be picked up
                    result = sarvam.wait_for_batch(job.job_id)
    except sarvam.SarvamError as exc:
        db.refresh(st)
        st.transcription_status = "failed"
        st.transcription_error = exc.message[:1000]
        st.translation_status = "not_applicable"
        if not exc.retryable:
            st.stt_job_id = None  # a fresh job on the next attempt
        audit.record(db, action="statement.transcription", summary=f"Transcription of '{st.title}' failed", user=None, case_id=st.case_id,
                     entity_type="statement", entity_id=st.id,
                     details={"error": st.transcription_error, "route": route, "status": exc.status, "code": exc.code,
                              **_prepared_details(prepared)})
        db.commit()
        return False
    db.refresh(st)
    if st.text:  # someone typed a transcript meanwhile: theirs is kept, the machine one is only recorded
        add_version(db, st, "original", result.text, f"machine:{result.provider}", note="Arrived after a transcript had been typed; not used")
        st.transcription_status = "completed"
        st.transcription_provider = result.provider
        db.commit()
        return True
    st.text = result.text
    st.transcript_segments = result.segments
    st.transcription_status = "completed"
    st.transcription_provider = result.provider
    st.transcription_error = None
    st.text_status = "transcribed"
    st.transcribed_at = utcnow()
    st.stt_job_id = None
    if st.language_source != "manual" and result.language:
        st.language, st.language_source, st.language_confidence = result.language, "detected", result.language_probability
    add_version(db, st, "original", st.text, f"machine:{result.provider}")
    audit.record(db, action="statement.transcription", summary=f"Transcribed '{st.title}' with {result.provider}", user=None, case_id=st.case_id,
                 entity_type="statement", entity_id=st.id,
                 details={"provider": result.provider, "language": st.language, "language_source": st.language_source,
                          "text_sha256": sha256_text(st.text), "original_sha256": st.sha256, "route": route,
                          **_prepared_details(prepared)})
    _plan_translation(st)
    db.commit()
    return True


def _prepared_details(prepared: "sarvam.PreparedAudio | None") -> dict[str, object]:
    """What was actually sent: the temporary audio copy's hash, length and how it was made from the original."""
    if prepared is None:
        return {}
    return {"sent_audio_sha256": prepared.sha256, "sent_audio_seconds": prepared.seconds, "sent_audio_made_with": prepared.settings}


def _translate(db: Session, st: Statement) -> None:
    if not st.text:
        st.translation_status = "not_applicable"
        db.commit()
        return
    st.translation_status = "processing"
    db.commit()
    source_text = st.text
    try:
        if not st.language:
            detected = sarvam.identify_language(source_text)
            if detected:
                st.language, st.language_source, st.language_confidence = detected, "detected", None
                db.commit()
        if not st.language:
            st.translation_status = "needs_language"
            st.translation_error = "The language could not be detected. Choose the statement's language, then translate."
            db.commit()
            return
        if sarvam.is_english(st.language):
            st.translation_status = "not_needed"
            st.translation_error = None
            db.commit()
            return
        result = sarvam.translate_to_english(source_text, st.language)
    except sarvam.SarvamError as exc:
        db.refresh(st)
        st.translation_status = "failed"
        st.translation_error = exc.message[:1000]
        audit.record(db, action="statement.translation", summary=f"Translation of '{st.title}' failed", user=None, case_id=st.case_id,
                     entity_type="statement", entity_id=st.id, details={"error": st.translation_error})
        db.commit()
        return
    db.refresh(st)
    source_sha = sha256_text(source_text)
    if st.translation_text:
        ensure_baseline(db, st, "translation")
    st.translation_text = result.text
    st.translation_status = "completed"
    st.translation_provider = result.provider
    st.translation_error = None
    st.translated_at = utcnow()
    st.translation_source_sha256 = source_sha
    st.translation_reviewed = False
    st.translation_reviewed_by_id = None
    st.translation_reviewed_at = None
    add_version(db, st, "translation", result.text, f"machine:{result.provider}", source_sha256=source_sha,
                note=f"{MACHINE_LABEL}. Translated from {sarvam.language_name(st.language)} in {result.pieces} part(s).")
    audit.record(db, action="statement.translation", summary=f"Translated '{st.title}' from {sarvam.language_name(st.language)} into English ({result.provider})",
                 user=None, case_id=st.case_id, entity_type="statement", entity_id=st.id,
                 details={"provider": result.provider, "source_language": st.language, "source_text_sha256": source_sha,
                          "translation_sha256": sha256_text(result.text), "parts": result.pieces})
    db.commit()


# ---- integrity of the original file ------------------------------------------------------------------


def verify_original(db: Session, st: Statement, user: User) -> dict[str, object]:
    if not st.stored_path or not st.sha256:
        raise ValidationFailed("This statement was typed in KATHAN and has no original file.")
    path = storage.absolute_path(st.stored_path)
    digest = hashlib.sha256()
    try:
        with path.open("rb") as fh:
            for chunk in iter(lambda: fh.read(1024 * 1024), b""):
                digest.update(chunk)
        current: str | None = digest.hexdigest()
    except OSError:
        current = None
    ok = current == st.sha256
    result = "intact" if ok else "missing" if current is None else "changed"
    audit.record(db, action="statement.integrity_checked", summary=f"Checked the original file of '{st.title}': {result}", user=user,
                 case_id=st.case_id, entity_type="statement", entity_id=st.id,
                 details={"result": result, "recorded_sha256": st.sha256, "current_sha256": current})
    db.commit()
    return {"result": result, "recorded_sha256": st.sha256, "current_sha256": current, "checked_at": utcnow()}
