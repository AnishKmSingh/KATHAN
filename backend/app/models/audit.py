from typing import Any

from sqlalchemy import DDL, JSON, BigInteger, ForeignKey, String, event
from sqlalchemy.orm import Mapped, mapped_column

from app.db.base import Base, CreatedAtMixin, IdMixin


class AuditLog(IdMixin, CreatedAtMixin, Base):
    """Append-only record of important investigator and system actions."""

    __tablename__ = "audit_logs"

    # Not a foreign key: entries must survive permanent deletion of their case.
    case_id: Mapped[str | None] = mapped_column(String(36), index=True)
    case_number: Mapped[str | None] = mapped_column(String(50))  # filled in when the case is permanently deleted
    user_id: Mapped[str | None] = mapped_column(ForeignKey("users.id", ondelete="SET NULL"), index=True)
    actor_name: Mapped[str] = mapped_column(String(200))
    action: Mapped[str] = mapped_column(String(60), index=True)
    entity_type: Mapped[str | None] = mapped_column(String(40))
    entity_id: Mapped[str | None] = mapped_column(String(36))
    summary: Mapped[str] = mapped_column(String(500))
    details: Mapped[dict[str, Any]] = mapped_column(JSON, default=dict)


# The database refuses to change or delete entries, whoever asks. Two exceptions lose nothing: filling in
# the Case ID when a case is permanently deleted, and clearing user_id if an account is removed
# (actor_name stays). The third is resetting the synthetic demo case (app/seed.py), one case at a time.
_PROTECT = """
CREATE OR REPLACE FUNCTION protect_audit_logs() RETURNS trigger LANGUAGE plpgsql AS $$
BEGIN
    IF TG_OP = 'UPDATE' THEN
        IF (to_jsonb(NEW) - 'case_number' - 'user_id') = (to_jsonb(OLD) - 'case_number' - 'user_id')
           AND (NEW.case_number IS NOT DISTINCT FROM OLD.case_number OR OLD.case_number IS NULL)
           AND (NEW.user_id IS NOT DISTINCT FROM OLD.user_id OR NEW.user_id IS NULL) THEN
            RETURN NEW;
        END IF;
    ELSIF TG_OP = 'DELETE' AND current_setting('kathan.demo_reset', true) = OLD.case_id THEN
        RETURN OLD;
    END IF;
    RAISE EXCEPTION 'Audit log entries cannot be changed or deleted.';
END $$
"""
for _ddl in (
    _PROTECT,
    "CREATE TRIGGER audit_logs_protect_rows BEFORE UPDATE OR DELETE ON audit_logs "
    "FOR EACH ROW EXECUTE FUNCTION protect_audit_logs()",
    "CREATE TRIGGER audit_logs_protect_table BEFORE TRUNCATE ON audit_logs "
    "FOR EACH STATEMENT EXECUTE FUNCTION protect_audit_logs()",
):
    event.listen(AuditLog.__table__, "after_create", DDL(_ddl))


class Report(IdMixin, CreatedAtMixin, Base):
    """A generated PDF investigation report (stored file + hash)."""

    __tablename__ = "reports"

    case_id: Mapped[str] = mapped_column(ForeignKey("cases.id", ondelete="CASCADE"), index=True)
    report_code: Mapped[str] = mapped_column(String(30))
    generated_by_id: Mapped[str | None] = mapped_column(ForeignKey("users.id", ondelete="SET NULL"))
    stored_path: Mapped[str] = mapped_column(String(500))
    file_size: Mapped[int] = mapped_column(BigInteger)
    sha256: Mapped[str] = mapped_column(String(64))
    based_on_run_id: Mapped[str | None] = mapped_column(ForeignKey("correlation_runs.id", ondelete="SET NULL"))
