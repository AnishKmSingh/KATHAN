"""revoked sessions: signing out ends the session on the server, not only in the browser

Revision ID: d3f81b6c2e75
Revises: b7e2f4a90c13
Create Date: 2026-12-13 20:00:00
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op


revision: str = 'd3f81b6c2e75'
down_revision: str | None = 'b7e2f4a90c13'
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.create_table(
        'revoked_sessions',
        sa.Column('id', sa.String(length=36), nullable=False),
        sa.Column('expires_at', sa.DateTime(timezone=True), nullable=False),
        sa.PrimaryKeyConstraint('id', name=op.f('pk_revoked_sessions')),
    )


def downgrade() -> None:
    op.drop_table('revoked_sessions')
