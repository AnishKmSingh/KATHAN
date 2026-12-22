"""Evidence integrity checks and the chain of custody of one evidence item.

There is no separate custody table: a custody event is an audit log entry about an evidence item.
Only real handling of the file is listed (CUSTODY_ACTIONS); analysis and AI findings never are.
"""

import hashlib
import logging
from datetime import timedelta
from pathlib import Path

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.errors import NotFoundError
from app.db.base import utcnow
from app.models import AuditLog, EvidenceItem, User
from app.schemas.evidence import CustodyEvent, CustodyOut, EvidenceVersion, FieldChange
from app.services import audit, storage
from app.services import evidence as evidence_svc

log = logging.getLogger(__name__)

UPLOADED = "evidence.uploaded"
VIEWED = "evidence.viewed"
DOWNLOADED = "evidence.downloaded"
CHECKED = "evidence.integrity_checked"
EDITED = "evidence.edited"
SUPERSEDED = "evidence.superseded"
CUSTODY_ACTIONS = (UPLOADED, VIEWED, DOWNLOADED, CHECKED, EDITED, SUPERSEDED, "evidence.approved", "evidence.rejected")

# Reopening the same item within this time is one viewing, not several.
VIEW_WINDOW = timedelta(minutes=15)

_CHUNK = 1024 * 1024


def _record(db: Session, item: EvidenceItem, user: User, action: str, summary: str, result: str, **details: str) -> AuditLog:
    return audit.record(
        db, action=action, summary=summary, user=user, case_id=item.case_id, entity_type="evidence", entity_id=item.id,
        details={"evidence_code": item.evidence_code, "result": result, **details},
    )


def record_view(db: Session, item: EvidenceItem, user: User) -> None:
    """The investigator opened this item. Commits."""
    # Lock the item so that two simultaneous requests cannot both record the same viewing.
    db.execute(select(EvidenceItem.id).where(EvidenceItem.id == item.id).with_for_update(key_share=True))
    seen = db.scalar(
        select(AuditLog.id)
        .where(
            AuditLog.entity_type == "evidence", AuditLog.entity_id == item.id, AuditLog.action == VIEWED,
            AuditLog.user_id == user.id, AuditLog.created_at > utcnow() - VIEW_WINDOW,
        )
        .limit(1)
    )
    if not seen:
        _record(db, item, user, VIEWED, f"Viewed evidence {item.label}", "opened")
    db.commit()


def open_for_download(db: Session, item: EvidenceItem, user: User) -> Path:
    """The path of the original file. The download, or the failed attempt, is recorded. Commits."""
    try:
        path = storage.absolute_path(item.stored_path)
        with path.open("rb"):
            pass
    except (NotFoundError, OSError) as exc:
        _record(
            db, item, user, DOWNLOADED, f"Download of evidence {item.label} failed: the stored file is unavailable",
            "failed", reason="The stored original file could not be opened.",
        )
        db.commit()
        raise NotFoundError("Stored file not found.") from exc
    _record(db, item, user, DOWNLOADED, f"Downloaded the original file of evidence {item.label}", "file_sent")
    db.commit()
    return path


def _hash_stored_file(item: EvidenceItem) -> str:
    """SHA-256 of the stored original, read in chunks. The file is opened read-only and never changed."""
    digest = hashlib.sha256()
    with storage.absolute_path(item.stored_path).open("rb") as f:
        while chunk := f.read(_CHUNK):
            digest.update(chunk)
    return digest.hexdigest()


def verify(db: Session, item: EvidenceItem, user: User) -> None:
    """Compare the stored original with the hash recorded at upload, and record the result. Commits."""
    hashes = {"recorded_sha256": item.sha256}
    try:
        calculated = _hash_stored_file(item)
    except (NotFoundError, OSError) as exc:
        log.warning("Integrity check of evidence %s could not be completed: %s", item.id, type(exc).__name__)
        result = "unavailable"
        outcome = "could not be completed"
        hashes["reason"] = (
            "The stored original file was not found." if isinstance(exc, NotFoundError) else "The stored original file could not be read."
        )
    else:
        hashes["calculated_sha256"] = calculated
        # VERIFIED only here: the whole file was read and its hash is the recorded one.
        result = "verified" if calculated == item.sha256 else "mismatch"
        outcome = "matches the hash recorded at upload" if result == "verified" else "MISMATCH, the file differs from the hash recorded at upload"
    _record(db, item, user, CHECKED, f"Integrity check of evidence {item.label}: {outcome}", result, **hashes)
    db.commit()


def history(db: Session, item: EvidenceItem) -> CustodyOut:
    """Every recorded handling event of this item, oldest first."""
    rows = db.execute(
        select(AuditLog, User.badge_id)
        .outerjoin(User, User.id == AuditLog.user_id)
        .where(
            AuditLog.case_id == item.case_id, AuditLog.entity_type == "evidence", AuditLog.entity_id == item.id,
            AuditLog.action.in_(CUSTODY_ACTIONS),
        )
        .order_by(AuditLog.created_at, AuditLog.id)
    ).all()
    events = [
        CustodyEvent(
            id=a.id,
            evidence_id=item.id,
            evidence_code=item.evidence_code,
            case_id=item.case_id,
            action=a.action,
            actor_name=a.actor_name,
            investigator_id=badge_id,
            created_at=a.created_at,
            # Uploads are only logged once the file has been stored and hashed.
            result="stored" if a.action == UPLOADED else a.details.get("result", "unknown"),
            reason=a.details.get("reason"),
            changes=[
                FieldChange(field=k, before=v, after=(a.details.get("after") or {}).get(k))
                for k, v in (a.details.get("before") or {}).items()
            ],
            sha256=a.details.get("sha256") if a.action == UPLOADED else a.details.get("calculated_sha256"),
        )
        for a, badge_id in rows
    ]
    return CustodyOut(
        evidence_id=item.id,
        evidence_code=item.evidence_code,
        case_id=item.case_id,
        last_check=next((e for e in reversed(events) if e.action == CHECKED), None),
        tracked_from_upload=any(a.action == UPLOADED and a.details.get("custody_tracked") is True for a, _ in rows),
        events=events,
    )


def version_list(db: Session, item: EvidenceItem) -> list[EvidenceVersion]:
    """Every version, newest first, with who replaced it and why (from its custody history)."""
    items = evidence_svc.versions(db, item)
    replaced = {
        a.entity_id: a
        for a in db.scalars(
            select(AuditLog).where(
                AuditLog.case_id == item.case_id, AuditLog.entity_type == "evidence", AuditLog.action == SUPERSEDED,
                AuditLog.entity_id.in_([i.id for i in items]),
            )
        )
    }
    out = []
    for i in items:
        uploader = db.get(User, i.uploaded_by_id) if i.uploaded_by_id else None
        a = replaced.get(i.id)
        out.append(
            EvidenceVersion(
                id=i.id, version=i.version, is_current=i.is_current, approval_status=i.approval_status, original_filename=i.original_filename, category=i.category,
                file_size=i.file_size, sha256=i.sha256, uploaded_at=i.created_at, uploaded_by_name=uploader.full_name if uploader else None,
                replaced_at=a.created_at if a else None, replaced_by_name=a.actor_name if a else None,
                replaced_reason=a.details.get("reason") if a else None,
            )
        )
    return out
