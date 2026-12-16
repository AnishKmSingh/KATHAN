"""person photographs, and the person roles victim and person of interest

Adds an optional profile photograph to each person, and renames the role
"subject" to "person_of_interest". All existing people and cases are kept.

Revision ID: e5a92c1d7f48
Revises: d3f81b6c2e75
Create Date: 2026-12-16 09:00:00
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op


revision: str = 'e5a92c1d7f48'
down_revision: str | None = 'd3f81b6c2e75'
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.add_column('persons', sa.Column('photo_path', sa.String(length=500), nullable=True))
    op.add_column('persons', sa.Column('photo_sha256', sa.String(length=64), nullable=True))
    op.add_column('persons', sa.Column('photo_updated_at', sa.DateTime(timezone=True), nullable=True))
    op.add_column('persons', sa.Column('photo_uploaded_by_id', sa.String(length=36), nullable=True))
    op.create_foreign_key(
        op.f('fk_persons_photo_uploaded_by_id_users'), 'persons', 'users', ['photo_uploaded_by_id'], ['id'], ondelete='SET NULL'
    )
    op.execute("UPDATE persons SET role = 'person_of_interest' WHERE role = 'subject'")


def downgrade() -> None:
    op.execute("UPDATE persons SET role = 'subject' WHERE role = 'person_of_interest'")
    op.execute("UPDATE persons SET role = 'other' WHERE role = 'victim'")
    op.drop_constraint(op.f('fk_persons_photo_uploaded_by_id_users'), 'persons', type_='foreignkey')
    op.drop_column('persons', 'photo_uploaded_by_id')
    op.drop_column('persons', 'photo_updated_at')
    op.drop_column('persons', 'photo_sha256')
    op.drop_column('persons', 'photo_path')
