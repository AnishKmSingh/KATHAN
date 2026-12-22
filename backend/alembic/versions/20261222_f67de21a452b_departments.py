"""Department postings and staff notifications."""
import sqlalchemy as sa
from alembic import op

revision = "f67de21a452b"
down_revision = "9ac5237db714"
branch_labels = depends_on = None


def upgrade():
    op.add_column("users", sa.Column("posting", sa.JSON()))
    op.add_column("users", sa.Column("unit_key", sa.String(500)))
    op.create_index("ix_users_unit_key", "users", ["unit_key"])
    op.add_column("users", sa.Column("posting_status", sa.String(16), nullable=False, server_default="legacy"))
    op.add_column("users", sa.Column("posting_note", sa.String(500), nullable=False, server_default=""))
    op.add_column("users", sa.Column("is_supervisor", sa.Boolean(), nullable=False, server_default="false"))
    op.add_column("otp_challenges", sa.Column("posting", sa.JSON()))
    op.create_table("staff_notices",
        sa.Column("id", sa.String(36), primary_key=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("user_id", sa.String(36), sa.ForeignKey("users.id", ondelete="CASCADE"), nullable=False),
        sa.Column("case_id", sa.String(36), sa.ForeignKey("cases.id", ondelete="CASCADE")),
        sa.Column("message", sa.Text(), nullable=False),
        sa.Column("read_at", sa.DateTime(timezone=True)),
    )
    op.create_index("ix_staff_notices_user_id", "staff_notices", ["user_id"])


def downgrade():
    op.drop_table("staff_notices")
    op.drop_column("otp_challenges", "posting")
    op.drop_index("ix_users_unit_key", table_name="users")
    for field in ("posting", "unit_key", "posting_status", "posting_note", "is_supervisor"):
        op.drop_column("users", field)
