"""Evidence vault: upload, parse, inspect.

Original files are stored once (hashed) and parsed into EvidenceRecord rows.
Parsing never modifies the stored file. Records are imported data, not AI output.
"""

import re
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import PurePath
from typing import Any, BinaryIO

from pypdf import PdfReader
from sqlalchemy import Select, delete, func, or_, select
from sqlalchemy.orm import Session

from app.core.config import get_settings
from app.core.errors import ConflictError, NotFoundError, ValidationFailed
from app.evidence.parsers import EvidenceParseError, load_rows, parse_rows
from app.models import Case, CaseMember, EvidenceItem, EvidenceNotification, EvidenceRecord, FindingEvidence, User
from app.schemas.evidence import EvidenceUpdate
from app.services import access, audit, storage

RECORD_EXT = {"csv", "json", "txt", "pdf"}
VIDEO_EXT = {"mp4", "mov", "avi", "mkv"}  # CCTV recordings; AI Video Intelligence makes a playable copy of AVI/MKV
VIDEO_MIME = {"mp4": "video/mp4", "mov": "video/quicktime", "avi": "video/x-msvideo", "mkv": "video/x-matroska"}
AUDIO_EXT = {"mp3", "mpeg", "mpga"}  # all MP3 audio; WhatsApp and others save it as .mpeg
EVIDENCE_EXT = RECORD_EXT | VIDEO_EXT | AUDIO_EXT
CATEGORIES = {"gps", "call", "wifi", "device", "cctv", "video", "other"}
CATEGORY_LABELS = {
    "gps": "GPS / location records",
    "call": "Call detail records (CDR)",
    "wifi": "Wi-Fi connection logs",
    "device": "Device activity logs",
    "cctv": "CCTV metadata",
    "video": "CCTV / video",
    "other": "Other records",
}
EDIT_LABELS = {
    "title": "title",
    "source_description": "source description",
    "category": "category",
    "period_from": "source period start",
    "period_to": "source period end",
    "camera_id": "camera ID",
    "camera_location": "camera location",
    "recording_started_at": "recording start",
}


def current_records(case_id: str) -> Select[tuple[EvidenceRecord]]:
    """The parsed rows of the case, without those of replaced files."""
    return (
        select(EvidenceRecord)
        .join(EvidenceItem, EvidenceItem.id == EvidenceRecord.evidence_item_id)
        .where(EvidenceRecord.case_id == case_id, EvidenceItem.is_current)
    )


def _looks_like_video(stream: BinaryIO, extension: str) -> bool:
    """Check the file's first bytes match its extension. Reads, then rewinds.

    MP4/MOV start with a box: 4 bytes of size, then 'ftyp' (or, in older QuickTime files, 'moov', 'mdat',
    'wide', 'free' or 'skip'). AVI is a RIFF file of type 'AVI '. MKV starts with the EBML header 1A 45 DF A3.
    """
    head = stream.read(16)
    stream.seek(0)
    if extension == "mp4":
        return len(head) >= 12 and head[4:8] == b"ftyp"
    if extension == "mov":
        return len(head) >= 12 and head[4:8] in {b"ftyp", b"moov", b"mdat", b"wide", b"free", b"skip"}
    if extension == "avi":
        return head[:4] == b"RIFF" and head[8:12] == b"AVI "
    if extension == "mkv":
        return head[:4] == b"\x1a\x45\xdf\xa3"
    return False


def _looks_like_mp3(stream: BinaryIO) -> bool:
    """MP3 audio starts with an ID3 tag or an MPEG layer III frame header. Reads, then rewinds."""
    head = stream.read(4096).lstrip(b"\x00")  # some encoders pad the start
    stream.seek(0)
    return head.startswith(b"ID3") or (len(head) >= 2 and head[0] == 0xFF and head[1] & 0xE6 == 0xE2)


def get_item(db: Session, item_id: str, user: User, role: str = "viewer") -> EvidenceItem:
    item = db.get(EvidenceItem, item_id)
    if not item or (item.approval_status != "approved" and access.role_in(db, item.case_id, user) == "viewer"):
        raise NotFoundError("Evidence item not found.")
    access.require(db, user, item.case_id, role, not_found="Evidence item not found.")
    return item


def get_record(db: Session, record_id: str, user: User, role: str = "viewer") -> EvidenceRecord:
    record = db.get(EvidenceRecord, record_id)
    if not record:
        raise NotFoundError("Evidence record not found.")
    access.require(db, user, record.case_id, role, not_found="Evidence record not found.")
    if access.role_in(db, record.case_id, user) == "viewer" and db.get(EvidenceItem, record.evidence_item_id).approval_status != "approved":
        raise NotFoundError("Evidence record not found.")
    return record


def list_items(
    db: Session, user: User, case_id: str | None = None, category: str | None = None, q: str | None = None
) -> list[EvidenceItem]:
    stmt = (
        select(EvidenceItem)
        .join(CaseMember, CaseMember.case_id == EvidenceItem.case_id)
        .where(
            CaseMember.user_id == user.id,
            or_(EvidenceItem.is_current, (EvidenceItem.approval_status == "pending") & (CaseMember.role != "viewer")),
        )
        .order_by(EvidenceItem.created_at.desc())
    )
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


def _create_item(
    db: Session,
    case: Case,
    user: User | None,
    *,
    code: str,
    version: int,
    file: BinaryIO,
    filename: str,
    mime_type: str | None,
    category: str,
    title: str | None,
    source_description: str,
    pending: bool = False,
    is_synthetic: bool = False,
    camera_id: str | None = None,
    camera_location: str | None = None,
    recording_started_at: datetime | None = None,
) -> EvidenceItem:
    """Check, store and hash one file, then parse it. Not committed."""
    if category not in CATEGORIES:
        raise ValidationFailed(f"Unknown evidence category '{category}'.")
    if title and len(title.strip()) > 255:
        raise ValidationFailed(f"The evidence title is too long ({len(title.strip())} characters; maximum 255).")
    extension = storage.file_extension(filename)
    is_video = extension in VIDEO_EXT
    is_audio = extension in AUDIO_EXT
    if is_video != (category == "video"):
        raise ValidationFailed(
            "Upload video files (MP4, MOV, AVI, MKV) under 'CCTV / video'."
            if is_video
            else "'CCTV / video' accepts MP4, MOV, AVI and MKV videos only. Upload CCTV event lists (CSV or JSON) under 'CCTV metadata'."
        )
    if is_video and not _looks_like_video(file, extension):
        raise ValidationFailed(f"This file is not a valid {extension.upper()} video, although its name ends in .{extension}.")
    if is_audio and not _looks_like_mp3(file):
        raise ValidationFailed(f"This file is not valid MP3 audio, although its name ends in .{extension}.")
    if camera_id and len(camera_id.strip()) > 100:
        raise ValidationFailed("The camera ID is too long (maximum 100 characters).")
    if camera_location and len(camera_location.strip()) > 255:
        raise ValidationFailed("The camera location is too long (maximum 255 characters).")
    if recording_started_at and recording_started_at.tzinfo is None:
        recording_started_at = recording_started_at.replace(tzinfo=timezone.utc)
    settings = get_settings()
    stored = storage.save_upload(
        file,
        filename,
        case.id,
        "evidence",
        VIDEO_EXT if is_video else RECORD_EXT | AUDIO_EXT,
        max_mb=settings.max_video_mb if is_video else settings.max_upload_mb,
    )
    duplicate = db.scalar(
        select(EvidenceItem).where(EvidenceItem.case_id == case.id, EvidenceItem.sha256 == stored.sha256, EvidenceItem.approval_status == "approved")
    )
    item = EvidenceItem(
        case_id=case.id,
        evidence_code=code,
        is_current=not pending,
        approval_status="pending" if pending else "approved",
        version=version,
        category=category,
        title=(title or stored.original_filename).strip(),
        source_description=source_description.strip(),
        original_filename=stored.original_filename,
        stored_path=stored.relative_path,
        file_type=stored.extension,
        mime_type=VIDEO_MIME[extension] if is_video else "audio/mpeg" if is_audio else mime_type,
        camera_id=(camera_id or "").strip() or None,
        camera_location=(camera_location or "").strip() or None,
        recording_started_at=recording_started_at,
        file_size=stored.size,
        sha256=stored.sha256,
        is_synthetic=is_synthetic,
        uploaded_by_id=user.id if user else None,
        processing_notes=[],
    )
    if duplicate:
        item.processing_notes.append(
            f"An identical file (same SHA-256) was already uploaded as {duplicate.label}."
        )
    db.add(item)
    db.flush()
    _process(db, item, case)
    return item


def _file_details(item: EvidenceItem) -> dict[str, Any]:
    return {
        "category": item.category,
        "original_filename": item.original_filename,
        "sha256": item.sha256,
        "file_size": item.file_size,
        "records": item.record_count,
        "rejected_rows": item.rejected_row_count,
        "version": item.version,
        "custody_tracked": True,  # views and downloads of this item are recorded from the start
    }


def upload_evidence(db: Session, case: Case, user: User | None, **fields: Any) -> EvidenceItem:
    """A new evidence item. `fields` are those of _create_item."""
    # One upload at a time per case, so that two cannot get the same code and look like versions of one item.
    db.execute(select(Case.id).where(Case.id == case.id).with_for_update(key_share=True))
    pending = user is not None and access.role_in(db, case.id, user) == "editor"
    item = _create_item(db, case, user, code=_next_code(db, case.id), version=1, pending=pending, **fields)
    if pending:
        reviewer_id = db.scalars(select(CaseMember.user_id).where(
            CaseMember.case_id == case.id, CaseMember.role == "owner"
        )).one()
        db.add(EvidenceNotification(
            user_id=reviewer_id, item_id=item.id,
            message=f"{user.full_name} submitted {item.evidence_code} ({item.title}) for approval in {case.case_number}.",
        ))
    audit.record(
        db,
        action="evidence.uploaded",
        summary=f"Uploaded evidence {item.evidence_code} '{item.title}' — {item.record_count} records ({item.processing_status})" + (" (waiting for approval)" if pending else ""),
        user=user,
        case_id=case.id,
        entity_type="evidence",
        entity_id=item.id,
        details=_file_details(item),
    )
    db.commit()
    db.refresh(item)
    return item


# ---- corrections -----------------------------------------------------------------


def _lock_current(db: Session, item: EvidenceItem) -> None:
    """Serialise corrections of one item, and allow them only on its current version."""
    db.refresh(item, with_for_update=True)
    if item.approval_status != "approved":
        raise ConflictError("Only approved evidence can be edited or replaced.")
    if not item.is_current:
        raise ConflictError(f"{item.evidence_code} version {item.version} has been replaced and is kept unchanged. Open the current version.")


def _aware(value: datetime | None) -> datetime | None:
    return value.replace(tzinfo=timezone.utc) if value and value.tzinfo is None else value


def _change_category(db: Session, item: EvidenceItem, category: str) -> None:
    """File the item under another category. CSV and JSON rows are read again from the unchanged original."""
    if category not in CATEGORIES:
        raise ValidationFailed(f"Unknown evidence category '{category}'.")
    if (category == "video") != (item.file_type in VIDEO_EXT):
        raise ValidationFailed("Video files belong under 'CCTV / video', and only video files do. If this is the wrong file, use Replace File.")
    item.category = category
    if item.file_type not in {"csv", "json"}:
        return
    cited = db.scalar(
        select(func.count(FindingEvidence.id))
        .join(EvidenceRecord, EvidenceRecord.id == FindingEvidence.evidence_record_id)
        .where(EvidenceRecord.evidence_item_id == item.id)
    )
    if cited:
        raise ConflictError(
            "An analysis has already used rows of this file, so they must stay as they are. To file it under another "
            "category, use Replace File with the same file and the right category. The earlier version is kept."
        )
    had_records = item.record_count > 0
    db.execute(delete(EvidenceRecord).where(EvidenceRecord.evidence_item_id == item.id))
    item.record_count = item.rejected_row_count = 0
    item.earliest_timestamp = item.latest_timestamp = None
    item.processing_notes = [n for n in item.processing_notes if n.startswith("An identical file")]
    case = db.get(Case, item.case_id)
    assert case
    _process(db, item, case)
    if had_records and item.record_count == 0:
        raise ValidationFailed(f"This file cannot be read as '{CATEGORY_LABELS[category]}', so nothing was changed. {' '.join(item.processing_notes)}")


def update_details(db: Session, item: EvidenceItem, data: EvidenceUpdate, user: User) -> EvidenceItem:
    """Correct the details of an item. The stored file, its name and its hash are never touched."""
    try:
        _lock_current(db, item)
        changes = data.model_dump(exclude_unset=True)
        for key in ("period_from", "period_to", "recording_started_at"):
            if key in changes:
                changes[key] = _aware(changes[key])
        for key in ("camera_id", "camera_location"):
            if key in changes:
                changes[key] = changes[key] or None
        changes = {k: v for k, v in changes.items() if v != getattr(item, k)}
        if not changes:
            return item
        if item.category != "video" and changes.keys() & {"camera_id", "camera_location", "recording_started_at"}:
            raise ValidationFailed("Camera details apply to video evidence only.")
        before = {k: getattr(item, k) for k in changes}
        if category := changes.pop("category", None):
            _change_category(db, item, category)
            changes["category"] = category
        for key, value in changes.items():
            setattr(item, key, value)
        if item.period_from and item.period_to and item.period_to < item.period_from:
            raise ValidationFailed("The source period ends before it starts.")
        audit.record(
            db,
            action="evidence.edited",
            summary=f"Edited evidence {item.label}: {', '.join(EDIT_LABELS[k] for k in before)}",
            user=user,
            case_id=item.case_id,
            entity_type="evidence",
            entity_id=item.id,
            details={
                "evidence_code": item.evidence_code,
                "version": item.version,
                "result": "updated",
                "before": {k: _text(v) for k, v in before.items()},
                "after": {k: _text(getattr(item, k)) for k in before},
            },
        )
        db.commit()
    except Exception:
        db.rollback()
        raise
    db.refresh(item)
    return item


def _text(value: Any) -> str | None:
    return value.astimezone(timezone.utc).isoformat() if isinstance(value, datetime) else value


def replace_file(
    db: Session,
    old: EvidenceItem,
    user: User,
    *,
    file: BinaryIO,
    filename: str,
    mime_type: str | None,
    category: str | None,
    reason: str,
    confirm: bool,
) -> EvidenceItem:
    """Add the correct file as the next version. The replaced version keeps its file, hash, records and history."""
    reason = reason.strip()
    if not 5 <= len(reason) <= 500:
        raise ValidationFailed("Give the reason for replacing the file (5 to 500 characters).")
    if not confirm:
        raise ValidationFailed("Confirm that the existing file will be superseded.")
    new_path = None
    try:
        _lock_current(db, old)
        case = db.get(Case, old.case_id)
        assert case
        category = category or old.category
        both_video = category == old.category == "video"
        new = _create_item(
            db,
            case,
            user,
            code=old.evidence_code,
            version=old.version + 1,
            file=file,
            filename=filename,
            mime_type=mime_type,
            category=category,
            # A title that was only the old file name would now be wrong.
            title=None if old.title == old.original_filename else old.title,
            source_description=old.source_description,
            camera_id=old.camera_id if both_video else None,
            camera_location=old.camera_location if both_video else None,
            # The source period and recording start described the replaced file, so they are not carried over.
        )
        new_path = new.stored_path
        if new.sha256 == old.sha256 and new.category == old.category:
            raise ValidationFailed("This is the same file as the current version, so there is nothing to replace.")
        old.is_current = False
        shared = {"evidence_code": old.evidence_code, "reason": reason}
        audit.record(
            db,
            action="evidence.superseded",
            summary=f"Evidence {old.evidence_code} version {old.version} '{old.original_filename}' superseded by version {new.version}: {reason}",
            user=user,
            case_id=case.id,
            entity_type="evidence",
            entity_id=old.id,
            details={**shared, "result": "superseded", "version": old.version, "sha256": old.sha256, "replaced_by": new.id, "new_version": new.version},
        )
        audit.record(
            db,
            action="evidence.uploaded",
            summary=f"Uploaded evidence {new.evidence_code} version {new.version} '{new.original_filename}', replacing version {old.version}: {reason}",
            user=user,
            case_id=case.id,
            entity_type="evidence",
            entity_id=new.id,
            details={**_file_details(new), **shared, "replaces": old.id, "replaces_version": old.version},
        )
        db.commit()
    except Exception:
        db.rollback()
        if new_path:  # this upload was not accepted, so its file belongs to nothing
            storage.delete_file(new_path)
        raise
    db.refresh(new)
    return new


def versions(db: Session, item: EvidenceItem) -> list[EvidenceItem]:
    """Every version of this item, newest first."""
    return list(
        db.scalars(
            select(EvidenceItem)
            .where(EvidenceItem.case_id == item.case_id, EvidenceItem.evidence_code == item.evidence_code)
            .order_by(EvidenceItem.version.desc())
        )
    )


def _process(db: Session, item: EvidenceItem, case: Case) -> None:
    path = storage.absolute_path(item.stored_path)
    notes = list(item.processing_notes)
    if item.file_type in VIDEO_EXT:
        # Video is kept exactly as uploaded. Its content is only analysed on request, by AI Video Intelligence,
        # which reads the stored file and writes its results separately.
        notes.append(
            "Video stored unchanged. CCTV event records whose video_filename matches this file name are linked to it. "
            "To search it for people or vehicles, run AI Video Intelligence."
        )
        item.processing_status = "stored_only"
        item.processing_notes = notes
        return
    if item.file_type in AUDIO_EXT:
        notes.append("Audio stored unchanged. Its content is not analysed. To transcribe a recording, add it under Statements.")
        item.processing_status = "stored_only"
        item.processing_notes = notes
        return
    if item.file_type in {"txt", "pdf"}:
        try:
            if item.file_type == "txt":
                text = path.read_bytes().decode("utf-8", errors="replace")
            else:
                text = "\n".join((p.extract_text() or "") for p in PdfReader(str(path)).pages)
            item.text_preview = text.strip()[:20000]
            if item.text_preview:
                notes.append("Document stored and text extracted for reading. It is not parsed into timed records.")
            elif item.file_type == "pdf":
                notes.append(
                    "Document stored unchanged, but no text was found in it. It may be a scanned image: KATHAN does not "
                    "read text from images (no OCR), so its content is not available for reading or analysis."
                )
            else:
                notes.append("Document stored unchanged. It contains no text.")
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


# ---- video ↔ CCTV event records ------------------------------------------------
# A CCTV metadata row names its recording in a `video_filename` column. It is linked to the
# video evidence with the same original file name in the same case. The link is worked out
# when it is needed, so it works whichever file was uploaded first.


def _norm_key(key: str) -> str:
    return re.sub(r"[^a-z0-9]+", "_", str(key).strip().lower()).strip("_")


def raw_value(record: EvidenceRecord, name: str) -> Any:
    for key, value in (record.raw or {}).items():
        if _norm_key(key) == name and value not in (None, "", "nan"):
            return value
    return None


def _file_key(name: Any) -> str | None:
    if name is None:
        return None
    base = PurePath(str(name).strip().replace("\\", "/")).name.strip().lower()
    return base or None


def _offset(record: EvidenceRecord, video: EvidenceItem) -> float | None:
    """Seconds into the video: the row's offset_seconds, else its time minus the recording start."""
    value = raw_value(record, "offset_seconds")
    try:
        if value is not None:
            seconds = float(value)
            return seconds if seconds >= 0 else None
    except (TypeError, ValueError):
        pass
    if video.recording_started_at and record.timestamp:
        seconds = (record.timestamp - video.recording_started_at).total_seconds()
        return seconds if seconds >= 0 else None
    return None


@dataclass
class VideoLink:
    video: EvidenceItem
    offset_seconds: float | None


def video_links(db: Session, case_id: str, replaced: EvidenceItem | None = None) -> dict[str, VideoLink]:
    """record id -> the video it points to, for every linked CCTV record of the case.

    `replaced`: look at this earlier version of a video instead of the current videos.
    """
    videos: dict[str, EvidenceItem] = {}
    for v in db.scalars(
        select(EvidenceItem)
        .where(EvidenceItem.case_id == case_id, EvidenceItem.category == "video", EvidenceItem.id == replaced.id if replaced else EvidenceItem.is_current)
        .order_by(EvidenceItem.created_at)
    ):
        key = _file_key(v.original_filename)
        if key:
            videos[key] = v  # if the same name was uploaded twice, the latest upload wins
    if not videos:
        return {}
    links: dict[str, VideoLink] = {}
    for r in db.scalars(current_records(case_id).where(EvidenceRecord.record_type == "cctv")):
        video = videos.get(_file_key(raw_value(r, "video_filename")) or "")
        if video:
            links[r.id] = VideoLink(video, _offset(r, video))
    return links


def linked_events(db: Session, video: EvidenceItem) -> list[tuple[EvidenceRecord, float | None]]:
    """The CCTV event records that point to this video, in time order."""
    links = video_links(db, video.case_id, None if video.is_current else video)
    ids = [rid for rid, link in links.items() if link.video.id == video.id]
    if not ids:
        return []
    records = db.scalars(select(EvidenceRecord).where(EvidenceRecord.id.in_(ids)))
    out = [(r, links[r.id].offset_seconds) for r in records]
    out.sort(key=lambda x: (x[1] is None, x[1] or 0, x[0].timestamp or datetime.min.replace(tzinfo=timezone.utc)))
    return out


def decide(db: Session, item_id: str, user: User, approve: bool, note: str) -> EvidenceItem:
    item = get_item(db, item_id, user)
    case = db.get(Case, item.case_id)
    db.refresh(case, with_for_update=True)
    access.require(db, user, case.id, "owner", not_found="Evidence item not found.")
    if case.status == "archived":
        raise ConflictError(access.ARCHIVED_MESSAGE)
    db.refresh(item, with_for_update=True)
    if item.approval_status != "pending":
        raise ConflictError("This evidence is no longer waiting for approval.")
    note = "" if approve else note.strip()
    if not approve and not 5 <= len(note) <= 500:
        raise ValidationFailed("Give a rejection reason of 5 to 500 characters.")
    result = "approved" if approve else "rejected"
    item.approval_status = result
    item.is_current = approve
    summary = f"{user.full_name} {result} {item.evidence_code} ({item.title}) in {case.case_number}."
    audit.record(
        db, action=f"evidence.{result}", summary=summary, user=user, case_id=case.id,
        entity_type="evidence", entity_id=item.id, details={"result": result, "reason": note},
    )
    if item.uploaded_by_id and item.uploaded_by_id != user.id:
        db.add(EvidenceNotification(
            user_id=item.uploaded_by_id, item_id=item.id,
            message=summary + (f" Reason: {note}" if note else ""),
        ))
    db.commit()
    db.refresh(item)
    return item
