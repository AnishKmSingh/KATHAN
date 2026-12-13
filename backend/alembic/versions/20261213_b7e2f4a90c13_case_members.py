"""case members: per-case access control

Existing cases stay with the account that created them. The synthetic demonstration case is
fictional and stays usable by the accounts that already exist. Nothing else is shared.

Revision ID: b7e2f4a90c13
Revises: a41d9c07be52
Create Date: 2026-12-13 18:00:00
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op


revision: str = 'b7e2f4a90c13'
down_revision: str | None = 'a41d9c07be52'
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.create_table(
        'case_members',
        sa.Column('case_id', sa.String(length=36), nullable=False),
        sa.Column('user_id', sa.String(length=36), nullable=False),
        sa.Column('role', sa.String(length=10), nullable=False),
        sa.Column('added_by_id', sa.String(length=36), nullable=True),
        sa.Column('updated_at', sa.DateTime(timezone=True), nullable=False),
        sa.Column('id', sa.String(length=36), nullable=False),
        sa.Column('created_at', sa.DateTime(timezone=True), nullable=False),
        sa.CheckConstraint("role IN ('owner', 'editor', 'analyst', 'viewer')", name=op.f('ck_case_members_role')),
        sa.ForeignKeyConstraint(['case_id'], ['cases.id'], name=op.f('fk_case_members_case_id_cases'), ondelete='CASCADE'),
        sa.ForeignKeyConstraint(['user_id'], ['users.id'], name=op.f('fk_case_members_user_id_users'), ondelete='CASCADE'),
        sa.ForeignKeyConstraint(['added_by_id'], ['users.id'], name=op.f('fk_case_members_added_by_id_users'), ondelete='SET NULL'),
        sa.PrimaryKeyConstraint('id', name=op.f('pk_case_members')),
        sa.UniqueConstraint('case_id', 'user_id', name='uq_case_members_case_user'),
    )
    op.create_index(op.f('ix_case_members_user_id'), 'case_members', ['user_id'], unique=False)
    op.create_index('uq_case_members_one_owner', 'case_members', ['case_id'], unique=True, postgresql_where=sa.text("role = 'owner'"))
    op.execute("""
        INSERT INTO case_members (id, case_id, user_id, role, added_by_id, created_at, updated_at)
        SELECT gen_random_uuid()::text, id, created_by_id, 'owner', created_by_id, created_at, now()
        FROM cases WHERE created_by_id IS NOT NULL
    """)
    op.execute("""
        INSERT INTO case_members (id, case_id, user_id, role, added_by_id, created_at, updated_at)
        SELECT gen_random_uuid()::text, c.id, u.id, 'editor', NULL, now(), now()
        FROM cases c CROSS JOIN users u
        WHERE c.is_synthetic AND NOT u.is_demo AND u.id IS DISTINCT FROM c.created_by_id
    """)


def downgrade() -> None:
    op.drop_index('uq_case_members_one_owner', table_name='case_members')
    op.drop_index(op.f('ix_case_members_user_id'), table_name='case_members')
    op.drop_table('case_members')
