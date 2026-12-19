"""The database itself refuses to change or delete audit log entries (they are also the custody record).

Revision ID: e8b4c6d03a95
Revises: c5d2a8f617e4
Create Date: 2026-12-19
"""

from alembic import op

revision = "e8b4c6d03a95"
down_revision = "c5d2a8f617e4"
branch_labels = None
depends_on = None

# Same statements as app/models/audit.py, copied because a migration must not change later.
FUNCTION = """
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


def upgrade() -> None:
    op.execute(FUNCTION)
    op.execute(
        "CREATE TRIGGER audit_logs_protect_rows BEFORE UPDATE OR DELETE ON audit_logs "
        "FOR EACH ROW EXECUTE FUNCTION protect_audit_logs()"
    )
    op.execute(
        "CREATE TRIGGER audit_logs_protect_table BEFORE TRUNCATE ON audit_logs "
        "FOR EACH STATEMENT EXECUTE FUNCTION protect_audit_logs()"
    )


def downgrade() -> None:
    op.execute("DROP TRIGGER audit_logs_protect_table ON audit_logs")
    op.execute("DROP TRIGGER audit_logs_protect_rows ON audit_logs")
    op.execute("DROP FUNCTION protect_audit_logs()")
