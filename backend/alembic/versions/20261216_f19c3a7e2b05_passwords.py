"""passwords: investigators sign in with a password after confirming their email once

Existing accounts keep working: they have no password yet ("!") and sign in by email
code until they set one.

Revision ID: f19c3a7e2b05
Revises: e5a92c1d7f48
Create Date: 2026-12-16 11:00:00
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op


revision: str = 'f19c3a7e2b05'
down_revision: str | None = 'e5a92c1d7f48'
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.add_column('users', sa.Column('failed_logins', sa.Integer(), server_default='0', nullable=False))
    op.add_column('users', sa.Column('locked_until', sa.DateTime(timezone=True), nullable=True))
    op.add_column('users', sa.Column('session_version', sa.Integer(), server_default='0', nullable=False))
    op.add_column('otp_challenges', sa.Column('password_hash', sa.String(length=255), nullable=True))


def downgrade() -> None:
    op.drop_column('otp_challenges', 'password_hash')
    op.drop_column('users', 'session_version')
    op.drop_column('users', 'locked_until')
    op.drop_column('users', 'failed_logins')
