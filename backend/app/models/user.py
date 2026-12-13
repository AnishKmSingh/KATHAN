from datetime import datetime

from sqlalchemy import Boolean, DateTime, Integer, String
from sqlalchemy.orm import Mapped, mapped_column

from app.db.base import Base, CreatedAtMixin, IdMixin


class User(IdMixin, CreatedAtMixin, Base):
    """An investigator account."""

    __tablename__ = "users"

    email: Mapped[str] = mapped_column(String(255), unique=True, index=True)
    full_name: Mapped[str] = mapped_column(String(200))
    role: Mapped[str] = mapped_column(String(100), default="Investigator")
    badge_id: Mapped[str | None] = mapped_column(String(50), unique=True, index=True)  # Investigator ID
    department: Mapped[str | None] = mapped_column(String(200))
    password_hash: Mapped[str] = mapped_column(String(255), default="!")  # "!" = no password; sign-in is by email OTP
    is_demo: Mapped[bool] = mapped_column(Boolean, default=False)
    is_active: Mapped[bool] = mapped_column(Boolean, default=True)
    last_login_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))


class RevokedSession(Base):
    """A signed-out session. Its token is refused until it would have expired anyway."""

    __tablename__ = "revoked_sessions"

    id: Mapped[str] = mapped_column(String(36), primary_key=True)  # the token's "jti"
    expires_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))


class OtpChallenge(IdMixin, CreatedAtMixin, Base):
    """A one-time code sent by email for sign-up, sign-in or deleting a case. Only a keyed hash of the code is stored."""

    __tablename__ = "otp_challenges"

    purpose: Mapped[str] = mapped_column(String(10))  # signup | login | case_del | case_wipe
    email: Mapped[str] = mapped_column(String(255), index=True)
    investigator_id: Mapped[str | None] = mapped_column(String(50))  # sign-up only
    full_name: Mapped[str | None] = mapped_column(String(200))  # sign-up only
    user_id: Mapped[str | None] = mapped_column(String(36))  # sign-in and case deletion
    case_id: Mapped[str | None] = mapped_column(String(36))  # case deletion only
    code_hash: Mapped[str] = mapped_column(String(64))
    delivery: Mapped[str] = mapped_column(String(10))  # email | console
    attempts: Mapped[int] = mapped_column(Integer, default=0)
    expires_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    consumed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
