from datetime import datetime

from sqlalchemy import JSON, ForeignKey, Text, Boolean, DateTime, Integer, String
from sqlalchemy.orm import Mapped, mapped_column

from app.db.base import Base, CreatedAtMixin, IdMixin


class User(IdMixin, CreatedAtMixin, Base):
    """An investigator account."""

    __tablename__ = "users"

    email: Mapped[str] = mapped_column(String(255), unique=True, index=True)
    full_name: Mapped[str] = mapped_column(String(200))
    role: Mapped[str] = mapped_column(String(100), default="Investigator")
    badge_id: Mapped[str | None] = mapped_column(String(50), unique=True, index=True)  # Investigator ID
    posting: Mapped[dict | None] = mapped_column(JSON)
    unit_key: Mapped[str | None] = mapped_column(String(500), index=True)
    posting_status: Mapped[str] = mapped_column(String(16), default="legacy", server_default="legacy")
    posting_note: Mapped[str] = mapped_column(String(500), default="", server_default="")
    is_supervisor: Mapped[bool] = mapped_column(Boolean, default=False, server_default="false")
    department: Mapped[str | None] = mapped_column(String(200))
    password_hash: Mapped[str] = mapped_column(String(255), default="!")  # "!" = no password yet; sign in by email code
    failed_logins: Mapped[int] = mapped_column(Integer, default=0, server_default="0")  # wrong passwords in a row
    locked_until: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))  # password sign-in paused until
    # Goes up when the password is changed or reset: sessions with an older number are refused.
    session_version: Mapped[int] = mapped_column(Integer, default=0, server_default="0")
    is_demo: Mapped[bool] = mapped_column(Boolean, default=False)
    is_active: Mapped[bool] = mapped_column(Boolean, default=True)
    last_login_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))


class RevokedSession(Base):
    """A signed-out session. Its token is refused until it would have expired anyway."""

    __tablename__ = "revoked_sessions"

    id: Mapped[str] = mapped_column(String(36), primary_key=True)  # the token's "jti"
    expires_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))


class OtpChallenge(IdMixin, CreatedAtMixin, Base):
    """A one-time code sent by email for sign-up, sign-in or a password reset. Only a keyed hash of the code is stored."""

    __tablename__ = "otp_challenges"

    purpose: Mapped[str] = mapped_column(String(10))  # signup | login | pw_reset
    email: Mapped[str] = mapped_column(String(255), index=True)
    investigator_id: Mapped[str | None] = mapped_column(String(50))  # sign-up only
    full_name: Mapped[str | None] = mapped_column(String(200))  # sign-up only
    user_id: Mapped[str | None] = mapped_column(String(36))  # sign-in and password reset
    posting: Mapped[dict | None] = mapped_column(JSON)
    code_hash: Mapped[str] = mapped_column(String(64))
    password_hash: Mapped[str | None] = mapped_column(String(255))  # sign-up: the chosen password, hashed
    delivery: Mapped[str] = mapped_column(String(10))  # email | console
    attempts: Mapped[int] = mapped_column(Integer, default=0)
    expires_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    consumed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))


class StaffNotice(IdMixin, CreatedAtMixin, Base):
    __tablename__ = "staff_notices"

    user_id: Mapped[str] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"), index=True)
    case_id: Mapped[str | None] = mapped_column(ForeignKey("cases.id", ondelete="CASCADE"))
    message: Mapped[str] = mapped_column(Text)
    read_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
