"""Evidence gaps (stage 2): follow-up tasks, task history and task generation status."""
import sqlalchemy as sa
from alembic import op

revision = "b81d4f2c9a63"
down_revision = "a3c9e5f1b274"
branch_labels = depends_on = None


def upgrade():
    op.create_table(
        "follow_up_tasks",
        sa.Column("id", sa.String(36), primary_key=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("case_id", sa.String(36), sa.ForeignKey("cases.id", ondelete="CASCADE"), nullable=False),
        sa.Column("gap_id", sa.String(36), sa.ForeignKey("evidence_gaps.id", ondelete="CASCADE"), nullable=False),
        sa.Column("task_code", sa.String(20), nullable=False),
        sa.Column("title", sa.String(255), nullable=False),
        sa.Column("description", sa.Text(), nullable=False),
        sa.Column("steps", sa.JSON(), nullable=False),
        sa.Column("evidence_to_collect", sa.Text(), nullable=False),
        sa.Column("status", sa.String(20), nullable=False),
        sa.Column("source", sa.String(10), nullable=False),
        sa.Column("assigned_to_id", sa.String(36), sa.ForeignKey("users.id", ondelete="SET NULL")),
        sa.Column("due_date", sa.Date()),
        sa.Column("created_by_id", sa.String(36), sa.ForeignKey("users.id", ondelete="SET NULL")),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.UniqueConstraint("case_id", "task_code", name="uq_follow_up_tasks_case_id"),
    )
    for col in ("case_id", "gap_id", "status"):
        op.create_index(f"ix_follow_up_tasks_{col}", "follow_up_tasks", [col])
    op.create_table(
        "task_claims",
        sa.Column("id", sa.String(36), primary_key=True),
        sa.Column("task_id", sa.String(36), sa.ForeignKey("follow_up_tasks.id", ondelete="CASCADE"), nullable=False),
        sa.Column("claim_id", sa.String(36), sa.ForeignKey("claims.id", ondelete="CASCADE"), nullable=False),
    )
    op.create_index("ix_task_claims_task_id", "task_claims", ["task_id"])
    op.create_index("ix_task_claims_claim_id", "task_claims", ["claim_id"])
    op.add_column("gap_events", sa.Column("task_id", sa.String(36), sa.ForeignKey("follow_up_tasks.id", ondelete="CASCADE")))
    op.create_index("ix_gap_events_task_id", "gap_events", ["task_id"])
    op.add_column("evidence_gaps", sa.Column("task_generation_status", sa.String(20), nullable=False, server_default="none"))
    op.add_column("evidence_gaps", sa.Column("task_generation_error", sa.Text()))
    op.add_column("evidence_gaps", sa.Column("task_generation_notes", sa.JSON(), nullable=False, server_default="[]"))


def downgrade():
    for col in ("task_generation_notes", "task_generation_error", "task_generation_status"):
        op.drop_column("evidence_gaps", col)
    op.drop_index("ix_gap_events_task_id", table_name="gap_events")
    op.drop_column("gap_events", "task_id")
    op.drop_table("task_claims")
    op.drop_table("follow_up_tasks")
