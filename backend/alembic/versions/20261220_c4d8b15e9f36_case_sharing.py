"""Verified investigators, and an optional way to share a case with all of them.

Existing accounts stay unverified and existing cases stay private.

Revision ID: c4d8b15e9f36
Revises: f2a9d7c41b60
Create Date: 2026-12-20
"""

import sqlalchemy as sa
from alembic import op

revision = "c4d8b15e9f36"
down_revision = "f2a9d7c41b60"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column("users", sa.Column("is_verified", sa.Boolean(), server_default=sa.false(), nullable=False))
    op.add_column("cases", sa.Column("visibility", sa.String(length=20), server_default="private", nullable=False))
    op.create_check_constraint(op.f("ck_cases_visibility"), "cases", "visibility IN ('private', 'verified')")


def downgrade() -> None:
    op.drop_constraint(op.f("ck_cases_visibility"), "cases", type_="check")
    op.drop_column("cases", "visibility")
    op.drop_column("users", "is_verified")
