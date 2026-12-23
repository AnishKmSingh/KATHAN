"""Find in CCTV (faces): face samples of tracked people, per-track face summaries, face references from case photographs (additive only).

Revision ID: c3f5a1e9d274
Revises: 4ad29b1fd82e
Create Date: 2026-12-22 18:20:26.529710
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op


revision: str = 'c3f5a1e9d274'
down_revision: str | None = '4ad29b1fd82e'
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:

    op.create_table('person_face_references',
    sa.Column('case_id', sa.String(length=36), nullable=False),
    sa.Column('person_id', sa.String(length=36), nullable=False),
    sa.Column('photo_sha256', sa.String(length=64), nullable=False),
    sa.Column('status', sa.String(length=12), nullable=False),
    sa.Column('error', sa.Text(), nullable=True),
    sa.Column('faces_in_photo', sa.Integer(), nullable=True),
    sa.Column('face_box', sa.JSON(), nullable=True),
    sa.Column('face_width_px', sa.Float(), nullable=True),
    sa.Column('quality', sa.Float(), nullable=True),
    sa.Column('model', sa.String(length=40), nullable=True),
    sa.Column('vector', sa.LargeBinary(), nullable=True),
    sa.Column('crop_path', sa.String(length=500), nullable=True),
    sa.Column('processed_at', sa.DateTime(timezone=True), nullable=True),
    sa.Column('id', sa.String(length=36), nullable=False),
    sa.Column('created_at', sa.DateTime(timezone=True), nullable=False),
    sa.ForeignKeyConstraint(['case_id'], ['cases.id'], name=op.f('fk_person_face_references_case_id_cases'), ondelete='CASCADE'),
    sa.ForeignKeyConstraint(['person_id'], ['persons.id'], name=op.f('fk_person_face_references_person_id_persons'), ondelete='CASCADE'),
    sa.PrimaryKeyConstraint('id', name=op.f('pk_person_face_references')),
    sa.UniqueConstraint('person_id', name=op.f('uq_person_face_references_person_id'))
    )
    op.create_index(op.f('ix_person_face_references_case_id'), 'person_face_references', ['case_id'], unique=False)
    op.create_table('video_face_tracks',
    sa.Column('id', sa.BigInteger(), autoincrement=True, nullable=False),
    sa.Column('job_id', sa.String(length=36), nullable=False),
    sa.Column('appearance_id', sa.String(length=36), nullable=False),
    sa.Column('frames_checked', sa.Integer(), nullable=False),
    sa.Column('faces_found', sa.Integer(), nullable=False),
    sa.Column('faces_too_small', sa.Integer(), nullable=False),
    sa.Column('faces_kept', sa.Integer(), nullable=False),
    sa.Column('largest_face_px', sa.Float(), nullable=False),
    sa.ForeignKeyConstraint(['appearance_id'], ['video_appearances.id'], name=op.f('fk_video_face_tracks_appearance_id_video_appearances'), ondelete='CASCADE'),
    sa.ForeignKeyConstraint(['job_id'], ['video_jobs.id'], name=op.f('fk_video_face_tracks_job_id_video_jobs'), ondelete='CASCADE'),
    sa.PrimaryKeyConstraint('id', name=op.f('pk_video_face_tracks')),
    sa.UniqueConstraint('job_id', 'appearance_id', name='uq_video_face_tracks_job_appearance')
    )
    op.create_index(op.f('ix_video_face_tracks_appearance_id'), 'video_face_tracks', ['appearance_id'], unique=False)
    op.create_index(op.f('ix_video_face_tracks_job_id'), 'video_face_tracks', ['job_id'], unique=False)
    op.create_table('video_faces',
    sa.Column('id', sa.BigInteger(), autoincrement=True, nullable=False),
    sa.Column('job_id', sa.String(length=36), nullable=False),
    sa.Column('appearance_id', sa.String(length=36), nullable=False),
    sa.Column('frame_number', sa.Integer(), nullable=False),
    sa.Column('seconds', sa.Float(), nullable=False),
    sa.Column('box', sa.JSON(), nullable=False),
    sa.Column('width_px', sa.Float(), nullable=False),
    sa.Column('detector_score', sa.Float(), nullable=False),
    sa.Column('frontal', sa.Float(), nullable=False),
    sa.Column('sharpness', sa.Float(), nullable=False),
    sa.Column('quality', sa.Float(), nullable=False),
    sa.Column('model', sa.String(length=40), nullable=False),
    sa.Column('vector', sa.LargeBinary(), nullable=False),
    sa.Column('crop_path', sa.String(length=500), nullable=True),
    sa.ForeignKeyConstraint(['appearance_id'], ['video_appearances.id'], name=op.f('fk_video_faces_appearance_id_video_appearances'), ondelete='CASCADE'),
    sa.ForeignKeyConstraint(['job_id'], ['video_jobs.id'], name=op.f('fk_video_faces_job_id_video_jobs'), ondelete='CASCADE'),
    sa.PrimaryKeyConstraint('id', name=op.f('pk_video_faces'))
    )
    op.create_index(op.f('ix_video_faces_appearance_id'), 'video_faces', ['appearance_id'], unique=False)
    op.create_index(op.f('ix_video_faces_job_id'), 'video_faces', ['job_id'], unique=False)



def downgrade() -> None:

    op.drop_index(op.f('ix_video_faces_job_id'), table_name='video_faces')
    op.drop_index(op.f('ix_video_faces_appearance_id'), table_name='video_faces')
    op.drop_table('video_faces')
    op.drop_index(op.f('ix_video_face_tracks_job_id'), table_name='video_face_tracks')
    op.drop_index(op.f('ix_video_face_tracks_appearance_id'), table_name='video_face_tracks')
    op.drop_table('video_face_tracks')
    op.drop_index(op.f('ix_person_face_references_case_id'), table_name='person_face_references')
    op.drop_table('person_face_references')

