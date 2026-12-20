"""Remove sharing with all verified investigators. Access is given to named investigators only.

Every case is open to its members only, as before c4d8b15e9f36. Audit entries are kept.

Revision ID: d7e3a90b5c18
Revises: c4d8b15e9f36
Create Date: 2026-12-20
"""

import sqlalchemy as sa
from alembic import op

revision = "d7e3a90b5c18"
down_revision = "c4d8b15e9f36"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.drop_constraint(op.f("ck_cases_visibility"), "cases", type_="check")
    op.drop_column("cases", "visibility")
    op.drop_column("users", "is_verified")


def downgrade() -> None:
    op.add_column("users", sa.Column("is_verified", sa.Boolean(), server_default=sa.false(), nullable=False))
    op.add_column("cases", sa.Column("visibility", sa.String(length=20), server_default="private", nullable=False))
    op.create_check_constraint(op.f("ck_cases_visibility"), "cases", "visibility IN ('private', 'verified')")
