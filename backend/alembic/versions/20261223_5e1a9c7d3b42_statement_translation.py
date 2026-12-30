"""Indian-language statements: detected language, English translation, investigator review and edit history (additive only).

Existing statements keep their text unchanged; their translation status starts as `not_applicable`.

Revision ID: 5e1a9c7d3b42
Revises: 7b2d4e8f1a63
Create Date: 2026-12-23 10:00:00
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "5e1a9c7d3b42"
down_revision: str | None = "7b2d4e8f1a63"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

_USER_FKS = ("text_reviewed_by_id", "translation_reviewed_by_id")


def upgrade() -> None:
    op.add_column("statements", sa.Column("language_source", sa.String(length=20), nullable=True))
    op.add_column("statements", sa.Column("language_confidence", sa.Float(), nullable=True))
    op.add_column("statements", sa.Column("stt_job_id", sa.String(length=64), nullable=True))
    op.add_column("statements", sa.Column("transcribed_at", sa.DateTime(timezone=True), nullable=True))
    op.add_column("statements", sa.Column("text_reviewed_by_id", sa.String(length=36), nullable=True))
    op.add_column("statements", sa.Column("text_reviewed_at", sa.DateTime(timezone=True), nullable=True))
    op.add_column("statements", sa.Column("translation_text", sa.Text(), nullable=False, server_default=""))
    op.add_column("statements", sa.Column("translation_status", sa.String(length=20), nullable=False, server_default="not_applicable"))
    op.add_column("statements", sa.Column("translation_provider", sa.String(length=60), nullable=True))
    op.add_column("statements", sa.Column("translation_error", sa.Text(), nullable=True))
    op.add_column("statements", sa.Column("translated_at", sa.DateTime(timezone=True), nullable=True))
    op.add_column("statements", sa.Column("translation_source_sha256", sa.String(length=64), nullable=True))
    op.add_column("statements", sa.Column("translation_reviewed", sa.Boolean(), nullable=False, server_default=sa.false()))
    op.add_column("statements", sa.Column("translation_reviewed_by_id", sa.String(length=36), nullable=True))
    op.add_column("statements", sa.Column("translation_reviewed_at", sa.DateTime(timezone=True), nullable=True))
    for col in _USER_FKS:
        op.create_foreign_key(op.f(f"fk_statements_{col}_users"), "statements", "users", [col], ["id"], ondelete="SET NULL")

    op.create_table(
        "statement_versions",
        sa.Column("case_id", sa.String(length=36), nullable=False),
        sa.Column("statement_id", sa.String(length=36), nullable=False),
        sa.Column("kind", sa.String(length=20), nullable=False),
        sa.Column("version", sa.Integer(), nullable=False),
        sa.Column("text", sa.Text(), nullable=False),
        sa.Column("text_sha256", sa.String(length=64), nullable=False),
        sa.Column("language", sa.String(length=20), nullable=True),
        sa.Column("origin", sa.String(length=80), nullable=False),
        sa.Column("reviewed", sa.Boolean(), nullable=False),
        sa.Column("source_sha256", sa.String(length=64), nullable=True),
        sa.Column("note", sa.String(length=500), nullable=True),
        sa.Column("created_by_id", sa.String(length=36), nullable=True),
        sa.Column("id", sa.String(length=36), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.ForeignKeyConstraint(["case_id"], ["cases.id"], name=op.f("fk_statement_versions_case_id_cases"), ondelete="CASCADE"),
        sa.ForeignKeyConstraint(["statement_id"], ["statements.id"], name=op.f("fk_statement_versions_statement_id_statements"), ondelete="CASCADE"),
        sa.ForeignKeyConstraint(["created_by_id"], ["users.id"], name=op.f("fk_statement_versions_created_by_id_users"), ondelete="SET NULL"),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_statement_versions")),
        sa.UniqueConstraint("statement_id", "kind", "version", name="uq_statement_versions_number"),
    )
    op.create_index(op.f("ix_statement_versions_case_id"), "statement_versions", ["case_id"], unique=False)
    op.create_index(op.f("ix_statement_versions_statement_id"), "statement_versions", ["statement_id"], unique=False)


def downgrade() -> None:
    op.drop_index(op.f("ix_statement_versions_statement_id"), table_name="statement_versions")
    op.drop_index(op.f("ix_statement_versions_case_id"), table_name="statement_versions")
    op.drop_table("statement_versions")
    for col in _USER_FKS:
        op.drop_constraint(op.f(f"fk_statements_{col}_users"), "statements", type_="foreignkey")
    for col in (
        "translation_reviewed_at", "translation_reviewed_by_id", "translation_reviewed", "translation_source_sha256",
        "translated_at", "translation_error", "translation_provider", "translation_status", "translation_text",
        "text_reviewed_at", "text_reviewed_by_id", "transcribed_at", "stt_job_id", "language_confidence", "language_source",
    ):
        op.drop_column("statements", col)
