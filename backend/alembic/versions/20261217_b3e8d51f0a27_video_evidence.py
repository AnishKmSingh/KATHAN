"""Video evidence: optional camera ID, camera location and recording start time.

Revision ID: b3e8d51f0a27
Revises: a7c4e19b3d62
Create Date: 2026-12-17
"""

import sqlalchemy as sa
from alembic import op

revision = "b3e8d51f0a27"
down_revision = "a7c4e19b3d62"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column("evidence_items", sa.Column("camera_id", sa.String(length=100), nullable=True))
    op.add_column("evidence_items", sa.Column("camera_location", sa.String(length=255), nullable=True))
    op.add_column("evidence_items", sa.Column("recording_started_at", sa.DateTime(timezone=True), nullable=True))


def downgrade() -> None:
    op.drop_column("evidence_items", "recording_started_at")
    op.drop_column("evidence_items", "camera_location")
    op.drop_column("evidence_items", "camera_id")
