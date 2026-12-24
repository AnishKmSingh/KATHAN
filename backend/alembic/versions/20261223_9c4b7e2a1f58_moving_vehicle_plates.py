"""Moving-vehicle number plates: multi-frame evidence per appearance and quality per plate read (additive only).

Existing appearances and plate reads are unchanged; the new columns stay empty for them.

Revision ID: 9c4b7e2a1f58
Revises: 5e1a9c7d3b42
Create Date: 2026-12-23 18:00:00
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "9c4b7e2a1f58"
down_revision: str | None = "5e1a9c7d3b42"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

_APPEARANCE = (
    ("plate_evidence", sa.String(length=16)),
    ("plate_masked", sa.String(length=16)),
    ("plate_frames", sa.Integer()),
    ("plate_frames_with_plate", sa.Integer()),
    ("plate_agreement", sa.Float()),
    ("plate_characters", sa.JSON()),
    ("plate_detector_confidence", sa.Float()),
    ("plate_recovered", sa.Boolean()),
)
_READ = (
    ("sharpness", sa.Float()),
    ("contrast", sa.Float()),
    ("quality", sa.Float()),
    ("variant", sa.String(length=20)),
    ("used", sa.Boolean()),
    ("crop_path", sa.String(length=500)),
)


def upgrade() -> None:
    for name, kind in _APPEARANCE:
        op.add_column("video_appearances", sa.Column(name, kind, nullable=True))
    for name, kind in _READ:
        op.add_column("video_plate_reads", sa.Column(name, kind, nullable=True))


def downgrade() -> None:
    for name, _ in reversed(_READ):
        op.drop_column("video_plate_reads", name)
    for name, _ in reversed(_APPEARANCE):
        op.drop_column("video_appearances", name)
