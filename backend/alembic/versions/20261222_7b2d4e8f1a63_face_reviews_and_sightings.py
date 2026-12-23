"""Find in CCTV (faces): investigator reviews of possible face matches, and an optional person link on evidence records for confirmed CCTV sightings (additive only).

Revision ID: 7b2d4e8f1a63
Revises: c3f5a1e9d274
Create Date: 2026-12-22 20:29:46.038268
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op


revision: str = '7b2d4e8f1a63'
down_revision: str | None = 'c3f5a1e9d274'
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:

    op.create_table('video_face_reviews',
    sa.Column('case_id', sa.String(length=36), nullable=False),
    sa.Column('person_id', sa.String(length=36), nullable=False),
    sa.Column('appearance_id', sa.String(length=36), nullable=False),
    sa.Column('status', sa.String(length=20), nullable=False),
    sa.Column('note', sa.Text(), nullable=True),
    sa.Column('score', sa.Float(), nullable=True),
    sa.Column('reviewed_by_id', sa.String(length=36), nullable=True),
    sa.Column('reviewed_at', sa.DateTime(timezone=True), nullable=False),
    sa.Column('id', sa.String(length=36), nullable=False),
    sa.ForeignKeyConstraint(['appearance_id'], ['video_appearances.id'], name=op.f('fk_video_face_reviews_appearance_id_video_appearances'), ondelete='CASCADE'),
    sa.ForeignKeyConstraint(['case_id'], ['cases.id'], name=op.f('fk_video_face_reviews_case_id_cases'), ondelete='CASCADE'),
    sa.ForeignKeyConstraint(['person_id'], ['persons.id'], name=op.f('fk_video_face_reviews_person_id_persons'), ondelete='CASCADE'),
    sa.ForeignKeyConstraint(['reviewed_by_id'], ['users.id'], name=op.f('fk_video_face_reviews_reviewed_by_id_users'), ondelete='SET NULL'),
    sa.PrimaryKeyConstraint('id', name=op.f('pk_video_face_reviews')),
    sa.UniqueConstraint('person_id', 'appearance_id', name='uq_video_face_reviews_person_appearance')
    )
    op.create_index(op.f('ix_video_face_reviews_appearance_id'), 'video_face_reviews', ['appearance_id'], unique=False)
    op.create_index(op.f('ix_video_face_reviews_case_id'), 'video_face_reviews', ['case_id'], unique=False)
    op.create_index(op.f('ix_video_face_reviews_person_id'), 'video_face_reviews', ['person_id'], unique=False)
    op.add_column('evidence_records', sa.Column('person_id', sa.String(length=36), nullable=True))
    op.create_index(op.f('ix_evidence_records_person_id'), 'evidence_records', ['person_id'], unique=False)
    op.create_foreign_key(op.f('fk_evidence_records_person_id_persons'), 'evidence_records', 'persons', ['person_id'], ['id'], ondelete='SET NULL')



def downgrade() -> None:

    op.drop_constraint(op.f('fk_evidence_records_person_id_persons'), 'evidence_records', type_='foreignkey')
    op.drop_index(op.f('ix_evidence_records_person_id'), table_name='evidence_records')
    op.drop_column('evidence_records', 'person_id')
    op.drop_index(op.f('ix_video_face_reviews_person_id'), table_name='video_face_reviews')
    op.drop_index(op.f('ix_video_face_reviews_case_id'), table_name='video_face_reviews')
    op.drop_index(op.f('ix_video_face_reviews_appearance_id'), table_name='video_face_reviews')
    op.drop_table('video_face_reviews')

