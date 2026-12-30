"""Clothing descriptions from statements, used to rank people in the CCTV by clothing (one new table, additive only).

Nothing existing is changed.

Revision ID: 6f3b8d2c1e74
Revises: 9c4b7e2a1f58
Create Date: 2026-12-23 20:00:00
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "6f3b8d2c1e74"
down_revision: str | None = "9c4b7e2a1f58"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.create_table(
        "clothing_descriptions",
        sa.Column("case_id", sa.String(length=36), nullable=False),
        sa.Column("statement_id", sa.String(length=36), nullable=True),
        sa.Column("person_id", sa.String(length=36), nullable=True),
        sa.Column("person_name", sa.String(length=200), nullable=False),
        sa.Column("top_colour", sa.String(length=30), nullable=True),
        sa.Column("bottom_colour", sa.String(length=30), nullable=True),
        sa.Column("headwear_colour", sa.String(length=30), nullable=True),
        sa.Column("carried", sa.JSON(), nullable=False),
        sa.Column("quote", sa.Text(), nullable=True),
        sa.Column("created_by_id", sa.String(length=36), nullable=True),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("id", sa.String(length=36), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.ForeignKeyConstraint(["case_id"], ["cases.id"], name=op.f("fk_clothing_descriptions_case_id_cases"), ondelete="CASCADE"),
        sa.ForeignKeyConstraint(["statement_id"], ["statements.id"], name=op.f("fk_clothing_descriptions_statement_id_statements"), ondelete="SET NULL"),
        sa.ForeignKeyConstraint(["person_id"], ["persons.id"], name=op.f("fk_clothing_descriptions_person_id_persons"), ondelete="SET NULL"),
        sa.ForeignKeyConstraint(["created_by_id"], ["users.id"], name=op.f("fk_clothing_descriptions_created_by_id_users"), ondelete="SET NULL"),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_clothing_descriptions")),
    )
    op.create_index(op.f("ix_clothing_descriptions_case_id"), "clothing_descriptions", ["case_id"], unique=False)
    op.create_index(op.f("ix_clothing_descriptions_statement_id"), "clothing_descriptions", ["statement_id"], unique=False)


def downgrade() -> None:
    op.drop_index(op.f("ix_clothing_descriptions_statement_id"), table_name="clothing_descriptions")
    op.drop_index(op.f("ix_clothing_descriptions_case_id"), table_name="clothing_descriptions")
    op.drop_table("clothing_descriptions")
