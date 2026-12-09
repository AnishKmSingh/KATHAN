"""Audit logging helper. Every important action calls `record()`."""

from typing import Any

from sqlalchemy.orm import Session

from app.models import AuditLog, User


def record(
    db: Session,
    *,
    action: str,
    summary: str,
    user: User | None,
    case_id: str | None = None,
    entity_type: str | None = None,
    entity_id: str | None = None,
    details: dict[str, Any] | None = None,
) -> AuditLog:
    entry = AuditLog(
        action=action,
        summary=summary[:500],
        user_id=user.id if user else None,
        actor_name=user.full_name if user else "KATHAN system",
        case_id=case_id,
        entity_type=entity_type,
        entity_id=entity_id,
        details=details or {},
    )
    db.add(entry)
    return entry
