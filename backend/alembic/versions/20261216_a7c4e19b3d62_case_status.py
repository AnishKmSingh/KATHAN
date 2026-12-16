"""Case status: solved / on hold / urgent, with who changed it and when.

"closed" becomes "solved"; the closure date is taken from the last update.

Revision ID: a7c4e19b3d62
Revises: f19c3a7e2b05
Create Date: 2026-12-16
"""

import sqlalchemy as sa
from alembic import op

revision = "a7c4e19b3d62"
down_revision = "f19c3a7e2b05"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column("cases", sa.Column("status_changed_at", sa.DateTime(timezone=True), nullable=True))
    op.add_column("cases", sa.Column("status_changed_by_id", sa.String(length=36), nullable=True))
    op.add_column("cases", sa.Column("solved_at", sa.DateTime(timezone=True), nullable=True))
    op.add_column("cases", sa.Column("is_urgent", sa.Boolean(), server_default=sa.text("false"), nullable=False))
    op.create_foreign_key(
        "fk_cases_status_changed_by_id_users", "cases", "users", ["status_changed_by_id"], ["id"], ondelete="SET NULL"
    )
    op.execute("UPDATE cases SET status = 'solved', solved_at = updated_at, status_changed_at = updated_at WHERE status = 'closed'")


def downgrade() -> None:
    op.execute("UPDATE cases SET status = 'closed' WHERE status = 'solved'")
    op.execute("UPDATE cases SET status = 'active' WHERE status = 'on_hold'")
    op.drop_constraint("fk_cases_status_changed_by_id_users", "cases", type_="foreignkey")
    op.drop_column("cases", "is_urgent")
    op.drop_column("cases", "solved_at")
    op.drop_column("cases", "status_changed_by_id")
    op.drop_column("cases", "status_changed_at")
