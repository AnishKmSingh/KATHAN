"""case deletion: recoverable deletes, and audit entries that outlive their case

Revision ID: a41d9c07be52
Revises: c7f7bc6436ed
Create Date: 2026-12-13 13:00:00
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op


revision: str = 'a41d9c07be52'
down_revision: str | None = 'c7f7bc6436ed'
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.add_column('cases', sa.Column('deleted_at', sa.DateTime(timezone=True), nullable=True))
    op.add_column('cases', sa.Column('deleted_by_id', sa.String(length=36), nullable=True))
    op.add_column('cases', sa.Column('deletion_reason', sa.String(length=40), nullable=True))
    op.add_column('cases', sa.Column('deletion_note', sa.String(length=500), nullable=True))
    op.create_index(op.f('ix_cases_deleted_at'), 'cases', ['deleted_at'], unique=False)
    op.create_foreign_key(op.f('fk_cases_deleted_by_id_users'), 'cases', 'users', ['deleted_by_id'], ['id'], ondelete='SET NULL')
    op.add_column('otp_challenges', sa.Column('case_id', sa.String(length=36), nullable=True))
    # Audit entries must survive permanent deletion of their case.
    op.add_column('audit_logs', sa.Column('case_number', sa.String(length=50), nullable=True))
    op.drop_constraint(op.f('fk_audit_logs_case_id_cases'), 'audit_logs', type_='foreignkey')


def downgrade() -> None:
    # Entries of permanently deleted cases have no case to point to any more.
    op.execute('UPDATE audit_logs SET case_id = NULL WHERE case_id NOT IN (SELECT id FROM cases)')
    op.create_foreign_key(op.f('fk_audit_logs_case_id_cases'), 'audit_logs', 'cases', ['case_id'], ['id'], ondelete='CASCADE')
    op.drop_column('audit_logs', 'case_number')
    op.drop_column('otp_challenges', 'case_id')
    op.drop_constraint(op.f('fk_cases_deleted_by_id_users'), 'cases', type_='foreignkey')
    op.drop_index(op.f('ix_cases_deleted_at'), table_name='cases')
    op.drop_column('cases', 'deletion_note')
    op.drop_column('cases', 'deletion_reason')
    op.drop_column('cases', 'deleted_by_id')
    op.drop_column('cases', 'deleted_at')
