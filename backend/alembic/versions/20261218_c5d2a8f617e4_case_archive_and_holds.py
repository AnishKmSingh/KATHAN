"""Case archive, legal / investigation holds; replaces "Deleted cases" and the "on hold" status.

Nothing is lost: a case in Deleted cases becomes an archived case, and a case that was "on hold"
goes back to "under review" with an investigation hold on it.

Revision ID: c5d2a8f617e4
Revises: b3e8d51f0a27
Create Date: 2026-12-18
"""

import sqlalchemy as sa
from alembic import op

revision = "c5d2a8f617e4"
down_revision = "b3e8d51f0a27"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column("cases", sa.Column("hold_type", sa.String(length=20), nullable=True))
    op.add_column("cases", sa.Column("hold_reason", sa.String(length=500), nullable=True))
    op.add_column("cases", sa.Column("hold_placed_at", sa.DateTime(timezone=True), nullable=True))
    op.add_column("cases", sa.Column("hold_placed_by_id", sa.String(length=36), nullable=True))
    op.create_foreign_key(
        "fk_cases_hold_placed_by_id_users", "cases", "users", ["hold_placed_by_id"], ["id"], ondelete="SET NULL"
    )
    op.execute(
        "UPDATE cases SET status = 'archived', solved_at = COALESCE(solved_at, deleted_at), "
        "status_changed_at = deleted_at, status_changed_by_id = deleted_by_id WHERE deleted_at IS NOT NULL"
    )
    op.execute(
        "UPDATE cases SET status = 'under_review', hold_type = 'investigation', "
        "hold_reason = 'Carried over from the former On hold status', "
        "hold_placed_at = COALESCE(status_changed_at, updated_at), hold_placed_by_id = status_changed_by_id "
        "WHERE status = 'on_hold'"
    )
    op.drop_index("ix_cases_deleted_at", table_name="cases")
    op.drop_constraint("fk_cases_deleted_by_id_users", "cases", type_="foreignkey")
    for column in ("deleted_at", "deleted_by_id", "deletion_reason", "deletion_note"):
        op.drop_column("cases", column)
    op.drop_column("otp_challenges", "case_id")  # deletions are confirmed with the password now, not an emailed code


def downgrade() -> None:
    op.add_column("otp_challenges", sa.Column("case_id", sa.String(length=36), nullable=True))
    op.add_column("cases", sa.Column("deleted_at", sa.DateTime(timezone=True), nullable=True))
    op.add_column("cases", sa.Column("deleted_by_id", sa.String(length=36), nullable=True))
    op.add_column("cases", sa.Column("deletion_reason", sa.String(length=40), nullable=True))
    op.add_column("cases", sa.Column("deletion_note", sa.String(length=500), nullable=True))
    op.create_foreign_key("fk_cases_deleted_by_id_users", "cases", "users", ["deleted_by_id"], ["id"], ondelete="SET NULL")
    op.create_index("ix_cases_deleted_at", "cases", ["deleted_at"])
    # The old version has no archive: archived cases become ordinary solved cases again.
    op.execute("UPDATE cases SET status = 'solved' WHERE status = 'archived'")
    op.execute("UPDATE cases SET status = 'on_hold' WHERE status = 'under_review' AND hold_type IS NOT NULL")
    op.drop_constraint("fk_cases_hold_placed_by_id_users", "cases", type_="foreignkey")
    for column in ("hold_placed_by_id", "hold_placed_at", "hold_reason", "hold_type"):
        op.drop_column("cases", column)
