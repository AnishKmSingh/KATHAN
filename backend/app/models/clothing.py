from datetime import datetime
from typing import Any

from sqlalchemy import JSON, DateTime, ForeignKey, String, Text
from sqlalchemy.orm import Mapped, mapped_column

from app.db.base import Base, CreatedAtMixin, IdMixin


class ClothingDescription(IdMixin, CreatedAtMixin, Base):
    """What a statement says someone was wearing, as recorded by an investigator.

    It is a description to search the CCTV with, never an identification: a clothing match only
    narrows down who to look at."""

    __tablename__ = "clothing_descriptions"

    case_id: Mapped[str] = mapped_column(ForeignKey("cases.id", ondelete="CASCADE"), index=True)
    statement_id: Mapped[str | None] = mapped_column(ForeignKey("statements.id", ondelete="SET NULL"), index=True)
    person_id: Mapped[str | None] = mapped_column(ForeignKey("persons.id", ondelete="SET NULL"))
    person_name: Mapped[str] = mapped_column(String(200))  # as described, e.g. "Arjun" or "Unknown person"
    top_colour: Mapped[str | None] = mapped_column(String(30))
    bottom_colour: Mapped[str | None] = mapped_column(String(30))
    headwear_colour: Mapped[str | None] = mapped_column(String(30))
    carried: Mapped[list[str] | Any] = mapped_column(JSON, default=list)  # e.g. ["laptop bag"]; not measured from frames
    quote: Mapped[str | None] = mapped_column(Text)  # the statement's own words
    created_by_id: Mapped[str | None] = mapped_column(ForeignKey("users.id", ondelete="SET NULL"))
    updated_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
