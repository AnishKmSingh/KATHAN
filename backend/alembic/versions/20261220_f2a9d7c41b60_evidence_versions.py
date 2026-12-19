"""Evidence versions (a replaced file stays as an earlier version) and an investigator-entered source period.

Existing evidence becomes version 1 and stays current.

Revision ID: f2a9d7c41b60
Revises: e8b4c6d03a95
Create Date: 2026-12-20
"""

import sqlalchemy as sa
from alembic import op

revision = "f2a9d7c41b60"
down_revision = "e8b4c6d03a95"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column("evidence_items", sa.Column("version", sa.Integer(), server_default="1", nullable=False))
    op.add_column("evidence_items", sa.Column("is_current", sa.Boolean(), server_default=sa.true(), nullable=False))
    op.add_column("evidence_items", sa.Column("period_from", sa.DateTime(timezone=True), nullable=True))
    op.add_column("evidence_items", sa.Column("period_to", sa.DateTime(timezone=True), nullable=True))
    op.create_unique_constraint("uq_evidence_items_case_id", "evidence_items", ["case_id", "evidence_code", "version"])


def downgrade() -> None:
    # Older code would show every version as separate current evidence with the same code.
    replaced = op.get_bind().scalar(sa.text("SELECT count(*) FROM evidence_items WHERE NOT is_current"))
    if replaced:
        raise RuntimeError(f"{replaced} replaced evidence files exist; this migration cannot be undone without losing their history.")
    op.drop_constraint("uq_evidence_items_case_id", "evidence_items", type_="unique")
    for column in ("period_to", "period_from", "is_current", "version"):
        op.drop_column("evidence_items", column)
