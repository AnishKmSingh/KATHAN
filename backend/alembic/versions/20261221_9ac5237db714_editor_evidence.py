"""Review new evidence submitted by editors."""

import sqlalchemy as sa
from alembic import op

revision = "9ac5237db714"
down_revision = "d7e3a90b5c18"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column("evidence_items", sa.Column("approval_status", sa.String(10), nullable=False, server_default="approved"))
    op.create_table(
        "evidence_notifications",
        sa.Column("id", sa.String(36), primary_key=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("item_id", sa.String(36), sa.ForeignKey("evidence_items.id", ondelete="CASCADE"), nullable=False),
        sa.Column("user_id", sa.String(36), sa.ForeignKey("users.id", ondelete="CASCADE"), nullable=False),
        sa.Column("message", sa.Text(), nullable=False),
        sa.Column("read_at", sa.DateTime(timezone=True)),
    )
    op.create_index("ix_evidence_notifications_user_id", "evidence_notifications", ["user_id"])


def downgrade() -> None:
    op.drop_table("evidence_notifications")
    op.drop_column("evidence_items", "approval_status")
