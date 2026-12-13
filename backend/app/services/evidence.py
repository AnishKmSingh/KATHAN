"""Evidence vault: upload, parse, inspect.

Original files are stored once (hashed) and parsed into EvidenceRecord rows.
Parsing never modifies the stored file. Records are imported data, not AI output.
"""

from typing import BinaryIO

from pypdf import PdfReader
from sqlalchemy import func, or_, select
from sqlalchemy.orm import Session

from app.core.errors import NotFoundError, ValidationFailed
from app.evidence.parsers import EvidenceParseError, load_rows, parse_rows
from app.models import Case, EvidenceItem, EvidenceRecord, User
from app.services import access, audit, storage

EVIDENCE_EXT = {"csv", "json", "txt", "pdf"}
CATEGORIES = {"gps", "call", "wifi", "device", "cctv", "other"}
CATEGORY_LABELS = {
    "gps": "GPS / location records",
    "call": "Call detail records (CDR)",
    "wifi": "Wi-Fi connection logs",
    "device": "Device activity logs",
    "cctv": "CCTV metadata",
    "other": "Other records",
}


def get_item(db: Session, item_id: str, user: User, role: str = "viewer") -> EvidenceItem:
    item = db.get(EvidenceItem, item_id)
    if not item:
        raise NotFoundError("Evidence item not found.")
    access.require(db, user, item.case_id, role, not_found="Evidence item not found.")
    return item


def get_record(db: Session, record_id: str, user: User, role: str = "viewer") -> EvidenceRecord:
    record = db.get(EvidenceRecord, record_id)
    if not record:
        raise NotFoundError("Evidence record not found.")
    access.require(db, user, record.case_id, role, not_found="Evidence record not found.")
    return record


def list_items(
    db: Session, user: User, case_id: str | None = None, category: str | None = None, q: str | None = None
) -> list[EvidenceItem]:
    stmt = select(EvidenceItem).where(EvidenceItem.case_id.in_(access.visible_case_ids(user))).order_by(EvidenceItem.created_at.desc())
    if case_id:
        stmt = stmt.where(EvidenceItem.case_id == case_id)
    if category:
        stmt = stmt.where(EvidenceItem.category == category)
    if q:
        like = f"%{q.strip()}%"
        stmt = stmt.where(
            or_(
                EvidenceItem.title.ilike(like),
                EvidenceItem.original_filename.ilike(like),
                EvidenceItem.evidence_code.ilike(like),
                EvidenceItem.source_description.ilike(like),
            )
        )
    return list(db.scalars(stmt))


def list_records(db: Session, item: EvidenceItem, q: str | None, limit: int, offset: int) -> tuple[int, list[EvidenceRecord]]:
    stmt = select(EvidenceRecord).where(EvidenceRecord.evidence_item_id == item.id)
    if q:
        like = f"%{q.strip()}%"
        stmt = stmt.where(
            or_(
                EvidenceRecord.device_id.ilike(like),
                EvidenceRecord.phone_from.ilike(like),
                EvidenceRecord.phone_to.ilike(like),
                EvidenceRecord.location_label.ilike(like),
                EvidenceRecord.event.ilike(like),
                EvidenceRecord.description.ilike(like),
                EvidenceRecord.timestamp_text.ilike(like),
            )
        )
    total = db.scalar(select(func.count()).select_from(stmt.subquery())) or 0
    rows = list(db.scalars(stmt.order_by(EvidenceRecord.row_index).limit(limit).offset(offset)))
    return total, rows


def _next_code(db: Session, case_id: str) -> str:
    codes = set(db.scalars(select(EvidenceItem.evidence_code).where(EvidenceItem.case_id == case_id)))
    n = len(codes) + 1
    while f"EV-{n:03d}" in codes:
        n += 1
    return f"EV-{n:03d}"


def upload_evidence(
    db: Session,
    case: Case,
    user: User | None,
    *,
    file: BinaryIO,
    filename: str,
    mime_type: str | None,
    category: str,
    title: str | None,
    source_description: str,
    is_synthetic: bool = False,
) -> EvidenceItem:
    if category not in CATEGORIES:
        raise ValidationFailed(f"Unknown evidence category '{category}'.")
    if title and len(title.strip()) > 255:
        raise ValidationFailed(f"The evidence title is too long ({len(title.strip())} characters; maximum 255).")
    stored = storage.save_upload(file, filename, case.id, "evidence", EVIDENCE_EXT)
    duplicate = db.scalar(
        select(EvidenceItem).where(EvidenceItem.case_id == case.id, EvidenceItem.sha256 == stored.sha256)
    )
    item = EvidenceItem(
        case_id=case.id,
        evidence_code=_next_code(db, case.id),
        category=category,
        title=(title or stored.original_filename).strip(),
        source_description=source_description.strip(),
        original_filename=stored.original_filename,
        stored_path=stored.relative_path,
        file_type=stored.extension,
        mime_type=mime_type,
        file_size=stored.size,
        sha256=stored.sha256,
        is_synthetic=is_synthetic,
        uploaded_by_id=user.id if user else None,
        processing_notes=[],
    )
    if duplicate:
        item.processing_notes.append(
            f"An identical file (same SHA-256) was already uploaded as {duplicate.evidence_code}."
        )
    db.add(item)
    db.flush()
    _process(db, item, case)
    audit.record(
        db,
        action="evidence.uploaded",
        summary=f"Uploaded evidence {item.evidence_code} '{item.title}' — {item.record_count} records ({item.processing_status})",
        user=user,
        case_id=case.id,
        entity_type="evidence",
        entity_id=item.id,
        details={
            "category": category,
            "original_filename": item.original_filename,
            "sha256": item.sha256,
            "file_size": item.file_size,
            "records": item.record_count,
            "rejected_rows": item.rejected_row_count,
        },
    )
    db.commit()
    db.refresh(item)
    return item


def _process(db: Session, item: EvidenceItem, case: Case) -> None:
    path = storage.absolute_path(item.stored_path)
    notes = list(item.processing_notes)
    if item.file_type in {"txt", "pdf"}:
        try:
            if item.file_type == "txt":
                text = path.read_bytes().decode("utf-8", errors="replace")
            else:
                text = "\n".join((p.extract_text() or "") for p in PdfReader(str(path)).pages)
            item.text_preview = text.strip()[:20000]
            notes.append("Document stored and text extracted for reading. It is not parsed into timed records.")
            item.processing_status = "stored_only"
        except Exception as exc:  # noqa: BLE001
            notes.append(f"Stored, but text could not be extracted: {exc}")
            item.processing_status = "stored_only"
        item.processing_notes = notes
        return

    try:
        rows = load_rows(path, item.file_type)
        result = parse_rows(rows, item.category, case.timezone)
    except EvidenceParseError as exc:
        item.processing_status = "failed"
        item.processing_notes = [*notes, str(exc)]
        return

    for rec in result.records:
        db.add(
            EvidenceRecord(
                evidence_item_id=item.id,
                case_id=case.id,
                row_index=rec.row_index,
                record_type=rec.record_type,
                timestamp=rec.timestamp,
                timestamp_text=rec.timestamp_text,
                raw=rec.raw,
                parse_warnings=rec.warnings,
                **{k: v for k, v in rec.fields.items() if v is not None},
            )
        )
    item.record_count = len(result.records)
    item.rejected_row_count = result.rejected
    if result.records:
        times = [r.timestamp for r in result.records]
        item.earliest_timestamp, item.latest_timestamp = min(times), max(times)
    tz_assumed = sum(1 for r in result.records if r.warnings and "interpreted as" in r.warnings[0])
    if tz_assumed:
        notes.append(f"{tz_assumed} timestamps had no timezone and were interpreted as {case.timezone}.")
    notes.extend(result.notes)
    if not result.records:
        item.processing_status = "failed"
    elif result.rejected:
        item.processing_status = "partially_processed"
    else:
        item.processing_status = "processed"
    item.processing_notes = notes
