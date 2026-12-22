"""Evidence gaps (stage 1): gap analysis runs, policy requirements, gaps, links and history."""
import sqlalchemy as sa
from alembic import op

revision = "a3c9e5f1b274"
down_revision = "f67de21a452b"
branch_labels = depends_on = None


def _id():
    return sa.Column("id", sa.String(36), primary_key=True)


def _created():
    return sa.Column("created_at", sa.DateTime(timezone=True), nullable=False)


def _fk(name, target, nullable=True, ondelete="CASCADE"):
    return sa.Column(name, sa.String(36), sa.ForeignKey(target, ondelete=ondelete), nullable=nullable)


def upgrade():
    op.create_table(
        "gap_analysis_runs",
        _id(),
        _created(),
        _fk("case_id", "cases.id", nullable=False),
        sa.Column("run_number", sa.Integer(), nullable=False),
        _fk("correlation_run_id", "correlation_runs.id", ondelete="SET NULL"),
        sa.Column("provider", sa.String(100), nullable=False),
        sa.Column("status", sa.String(20), nullable=False),
        sa.Column("error", sa.Text()),
        sa.Column("statements_count", sa.Integer(), nullable=False),
        sa.Column("evidence_count", sa.Integer(), nullable=False),
        sa.Column("claims_count", sa.Integer(), nullable=False),
        sa.Column("findings_count", sa.Integer(), nullable=False),
        sa.Column("requirements_count", sa.Integer(), nullable=False),
        sa.Column("gaps_created", sa.Integer(), nullable=False),
        sa.Column("validation_notes", sa.JSON(), nullable=False),
        _fk("triggered_by_id", "users.id", ondelete="SET NULL"),
        sa.Column("finished_at", sa.DateTime(timezone=True)),
        sa.UniqueConstraint("case_id", "run_number", name="uq_gap_analysis_runs_case_id"),
    )
    op.create_index("ix_gap_analysis_runs_case_id", "gap_analysis_runs", ["case_id"])

    op.create_table(
        "policy_scans",
        _id(),
        _created(),
        _fk("evidence_item_id", "evidence_items.id", nullable=False),
        _fk("case_id", "cases.id", nullable=False),
        _fk("analysis_run_id", "gap_analysis_runs.id", ondelete="SET NULL"),
        sa.Column("provider", sa.String(100), nullable=False),
        sa.Column("is_policy", sa.Boolean(), nullable=False),
        sa.Column("requirement_count", sa.Integer(), nullable=False),
        sa.UniqueConstraint("evidence_item_id", name="uq_policy_scans_evidence_item_id"),
    )
    op.create_index("ix_policy_scans_case_id", "policy_scans", ["case_id"])

    op.create_table(
        "policy_requirements",
        _id(),
        _created(),
        _fk("case_id", "cases.id", nullable=False),
        _fk("evidence_item_id", "evidence_items.id", nullable=False),
        _fk("scan_id", "policy_scans.id", nullable=False),
        sa.Column("requirement_code", sa.String(20), nullable=False),
        sa.Column("requirement", sa.Text(), nullable=False),
        sa.Column("source_quote", sa.Text(), nullable=False),
        sa.Column("section", sa.String(255)),
        sa.Column("applies_to", sa.String(255)),
        sa.Column("evidence_of_compliance", sa.Text()),
    )
    for col in ("case_id", "evidence_item_id", "scan_id"):
        op.create_index(f"ix_policy_requirements_{col}", "policy_requirements", [col])

    op.create_table(
        "evidence_gaps",
        _id(),
        _created(),
        _fk("case_id", "cases.id", nullable=False),
        sa.Column("gap_code", sa.String(20), nullable=False),
        sa.Column("title", sa.String(255), nullable=False),
        sa.Column("description", sa.Text(), nullable=False),
        sa.Column("reason", sa.Text(), nullable=False),
        sa.Column("gap_type", sa.String(30), nullable=False),
        sa.Column("policy_assessment", sa.String(30), nullable=False),
        sa.Column("priority", sa.String(10), nullable=False),
        sa.Column("status", sa.String(20), nullable=False),
        sa.Column("suggested_evidence", sa.Text(), nullable=False),
        sa.Column("source", sa.String(10), nullable=False),
        _fk("analysis_run_id", "gap_analysis_runs.id", ondelete="SET NULL"),
        sa.Column("source_findings", sa.JSON(), nullable=False),
        _fk("created_by_id", "users.id", ondelete="SET NULL"),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.UniqueConstraint("case_id", "gap_code", name="uq_evidence_gaps_case_id"),
    )
    op.create_index("ix_evidence_gaps_case_id", "evidence_gaps", ["case_id"])
    op.create_index("ix_evidence_gaps_status", "evidence_gaps", ["status"])

    op.create_table(
        "gap_links",
        _id(),
        _fk("gap_id", "evidence_gaps.id", nullable=False),
        _fk("claim_id", "claims.id"),
        _fk("evidence_record_id", "evidence_records.id"),
        _fk("evidence_item_id", "evidence_items.id"),
        _fk("requirement_id", "policy_requirements.id"),
    )
    for col in ("gap_id", "claim_id", "evidence_record_id", "evidence_item_id", "requirement_id"):
        op.create_index(f"ix_gap_links_{col}", "gap_links", [col])

    op.create_table(
        "gap_events",
        _id(),
        _created(),
        _fk("gap_id", "evidence_gaps.id", nullable=False),
        _fk("user_id", "users.id", ondelete="SET NULL"),
        sa.Column("actor_name", sa.String(200), nullable=False),
        sa.Column("action", sa.String(40), nullable=False),
        sa.Column("summary", sa.String(500), nullable=False),
        sa.Column("details", sa.JSON(), nullable=False),
    )
    op.create_index("ix_gap_events_gap_id", "gap_events", ["gap_id"])


def downgrade():
    for table in ("gap_events", "gap_links", "evidence_gaps", "policy_requirements", "policy_scans", "gap_analysis_runs"):
        op.drop_table(table)
