from datetime import date, datetime
from typing import Any

from sqlalchemy import JSON, Boolean, CheckConstraint, Date, DateTime, Float, ForeignKey, Index, String, Text, UniqueConstraint, text
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.db.base import Base, CreatedAtMixin, IdMixin, utcnow


class Case(IdMixin, CreatedAtMixin, Base):
    """An investigation. Every other entity belongs to exactly one case."""

    __tablename__ = "cases"
    __table_args__ = (CheckConstraint("visibility IN ('private', 'verified')", name="visibility"),)

    case_number: Mapped[str] = mapped_column(String(50), unique=True, index=True)
    title: Mapped[str] = mapped_column(String(255))
    description: Mapped[str] = mapped_column(Text, default="")
    category: Mapped[str] = mapped_column(String(80))
    # active | under_review | solved | archived. Changed only by an investigator, never by the analysis.
    status: Mapped[str] = mapped_column(String(30), default="active", index=True)
    status_changed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    status_changed_by_id: Mapped[str | None] = mapped_column(ForeignKey("users.id", ondelete="SET NULL"))
    solved_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))  # when it was solved; kept while archived
    # Urgent is a separate flag an investigator sets by hand; nothing sets it automatically.
    is_urgent: Mapped[bool] = mapped_column(Boolean, default=False, server_default=text("false"))
    incident_date: Mapped[date | None] = mapped_column(Date)
    location: Mapped[str | None] = mapped_column(String(255))
    timezone: Mapped[str] = mapped_column(String(64), default="Asia/Kolkata")
    is_synthetic: Mapped[bool] = mapped_column(Boolean, default=False)
    # private = members only | verified = every verified investigator may also read it. See services/access.py.
    visibility: Mapped[str] = mapped_column(String(20), default="private", server_default="private")
    # Who created the case (history). It never decides access.
    created_by_id: Mapped[str | None] = mapped_column(ForeignKey("users.id", ondelete="SET NULL"))
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow, onupdate=utcnow)
    last_accessed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    # A hold forbids permanent deletion until the owner releases it. Empty = no hold.
    hold_type: Mapped[str | None] = mapped_column(String(20))  # legal | investigation
    hold_reason: Mapped[str | None] = mapped_column(String(500))
    hold_placed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    hold_placed_by_id: Mapped[str | None] = mapped_column(ForeignKey("users.id", ondelete="SET NULL"))

    persons: Mapped[list["Person"]] = relationship(back_populates="case", cascade="all, delete-orphan")
    locations: Mapped[list["Location"]] = relationship(back_populates="case", cascade="all, delete-orphan")


class CaseMember(IdMixin, CreatedAtMixin, Base):
    """An investigator's access to a case. Without a row here, only a verified investigator can see it, and only if it is shared."""

    __tablename__ = "case_members"
    __table_args__ = (
        UniqueConstraint("case_id", "user_id", name="uq_case_members_case_user"),
        CheckConstraint("role IN ('owner', 'editor', 'analyst', 'viewer')", name="role"),
        Index("uq_case_members_one_owner", "case_id", unique=True, postgresql_where=text("role = 'owner'")),
    )

    case_id: Mapped[str] = mapped_column(ForeignKey("cases.id", ondelete="CASCADE"))
    user_id: Mapped[str] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"), index=True)
    role: Mapped[str] = mapped_column(String(10))  # owner | editor | analyst | viewer
    added_by_id: Mapped[str | None] = mapped_column(ForeignKey("users.id", ondelete="SET NULL"))  # empty = the system
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow, onupdate=utcnow)


class Person(IdMixin, CreatedAtMixin, Base):
    """A person involved in a case, with identifiers the investigator associated with them.

    Phone numbers / device IDs here are *investigator-entered associations*, not
    proof that the person used the device at any given moment.
    """

    __tablename__ = "persons"

    case_id: Mapped[str] = mapped_column(ForeignKey("cases.id", ondelete="CASCADE"), index=True)
    name: Mapped[str] = mapped_column(String(200))
    role: Mapped[str] = mapped_column(String(50), default="other")  # complainant | victim | witness | person_of_interest | other
    aliases: Mapped[list[str]] = mapped_column(JSON, default=list)
    phone_numbers: Mapped[list[str]] = mapped_column(JSON, default=list)
    device_ids: Mapped[list[str]] = mapped_column(JSON, default=list)
    notes: Mapped[str] = mapped_column(Text, default="")
    # Optional profile photograph: a cleaned copy (no metadata) in case storage, served only through the API.
    photo_path: Mapped[str | None] = mapped_column(String(500))
    photo_sha256: Mapped[str | None] = mapped_column(String(64))
    photo_updated_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    photo_uploaded_by_id: Mapped[str | None] = mapped_column(ForeignKey("users.id", ondelete="SET NULL"))

    case: Mapped[Case] = relationship(back_populates="persons")


class Location(IdMixin, CreatedAtMixin, Base):
    """A named place relevant to the case (e.g. a residence), used for location matching."""

    __tablename__ = "locations"

    case_id: Mapped[str] = mapped_column(ForeignKey("cases.id", ondelete="CASCADE"), index=True)
    name: Mapped[str] = mapped_column(String(200))
    kind: Mapped[str] = mapped_column(String(50), default="place")  # residence | workplace | place
    latitude: Mapped[float | None] = mapped_column(Float)
    longitude: Mapped[float | None] = mapped_column(Float)
    radius_m: Mapped[float] = mapped_column(Float, default=200)
    associated_person_id: Mapped[str | None] = mapped_column(ForeignKey("persons.id", ondelete="SET NULL"))
    wifi_ssids: Mapped[list[str]] = mapped_column(JSON, default=list)
    keywords: Mapped[list[str]] = mapped_column(JSON, default=list)  # words that refer to this place
    extra: Mapped[dict[str, Any]] = mapped_column(JSON, default=dict)

    case: Mapped[Case] = relationship(back_populates="locations")
