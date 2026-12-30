"""Join two lines of database changes made in parallel: Ask KATHAN chats (and the video work before them)
and evidence gaps with follow-up tasks. No tables are changed here.

Revision ID: c4e8a2d6f0b1
Revises: b7d2e4f1a9c3, b81d4f2c9a63
Create Date: 2026-12-30 21:00:00
"""

from collections.abc import Sequence

revision: str = "c4e8a2d6f0b1"
down_revision: str | Sequence[str] | None = ("b7d2e4f1a9c3", "b81d4f2c9a63")
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    pass


def downgrade() -> None:
    pass
