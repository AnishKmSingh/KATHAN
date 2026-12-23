from datetime import date, datetime
from typing import Any

from sqlalchemy import JSON, BigInteger, Boolean, Date, DateTime, Float, ForeignKey, Integer, String, Text, UniqueConstraint
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.db.base import Base, CreatedAtMixin, IdMixin, utcnow


class Statement(IdMixin, CreatedAtMixin, Base):
    """A statement given by a person. The original file (if any) is preserved untouched."""

    __tablename__ = "statements"

    case_id: Mapped[str] = mapped_column(ForeignKey("cases.id", ondelete="CASCADE"), index=True)
    person_id: Mapped[str | None] = mapped_column(ForeignKey("persons.id", ondelete="SET NULL"), index=True)
    title: Mapped[str] = mapped_column(String(255))
    source_type: Mapped[str] = mapped_column(String(20))  # text | txt | pdf | audio | video
    statement_date: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    reference_date: Mapped[date | None] = mapped_column(Date)  # date the described events happened on
    language: Mapped[str | None] = mapped_column(String(20))

    original_filename: Mapped[str | None] = mapped_column(String(255))
    stored_path: Mapped[str | None] = mapped_column(String(500))
    mime_type: Mapped[str | None] = mapped_column(String(120))
    file_size: Mapped[int | None] = mapped_column(BigInteger)
    sha256: Mapped[str | None] = mapped_column(String(64))

    text: Mapped[str] = mapped_column(Text, default="")
    # extracted | manual | transcribed | pending | failed
    text_status: Mapped[str] = mapped_column(String(20), default="manual")
    text_reviewed: Mapped[bool] = mapped_column(Boolean, default=False)
    # not_applicable | completed | unavailable | failed
    transcription_status: Mapped[str] = mapped_column(String(20), default="not_applicable")
    transcription_provider: Mapped[str | None] = mapped_column(String(50))
    transcription_error: Mapped[str | None] = mapped_column(Text)
    transcript_segments: Mapped[list[dict[str, Any]]] = mapped_column(JSON, default=list)

    # not_started | completed | failed
    extraction_status: Mapped[str] = mapped_column(String(20), default="not_started")
    extraction_method: Mapped[str | None] = mapped_column(String(50))
    extraction_error: Mapped[str | None] = mapped_column(Text)
    extracted_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))

    is_synthetic: Mapped[bool] = mapped_column(Boolean, default=False)
    created_by_id: Mapped[str | None] = mapped_column(ForeignKey("users.id", ondelete="SET NULL"))

    # ---- language and English translation (Indian-language statements) ----
    language_source: Mapped[str | None] = mapped_column(String(20))  # manual | detected
    language_confidence: Mapped[float | None] = mapped_column(Float)  # speech-to-text's own probability, if given
    stt_job_id: Mapped[str | None] = mapped_column(String(64))  # Sarvam Batch API job of a long recording
    transcribed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    text_reviewed_by_id: Mapped[str | None] = mapped_column(ForeignKey("users.id", ondelete="SET NULL"))
    text_reviewed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    # English version. Machine translations stay labelled as such until an investigator reviews them.
    translation_text: Mapped[str] = mapped_column(Text, default="")
    # not_applicable | not_needed | needs_language | pending | processing | completed | failed | unavailable
    translation_status: Mapped[str] = mapped_column(String(20), default="not_applicable")
    translation_provider: Mapped[str | None] = mapped_column(String(60))
    translation_error: Mapped[str | None] = mapped_column(Text)
    translated_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    translation_source_sha256: Mapped[str | None] = mapped_column(String(64))  # SHA-256 of the original text translated
    translation_reviewed: Mapped[bool] = mapped_column(Boolean, default=False)
    translation_reviewed_by_id: Mapped[str | None] = mapped_column(ForeignKey("users.id", ondelete="SET NULL"))
    translation_reviewed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))

    claims: Mapped[list["Claim"]] = relationship(
        back_populates="statement", cascade="all, delete-orphan", order_by="Claim.sequence"
    )


class StatementVersion(IdMixin, CreatedAtMixin, Base):
    """One saved version of a statement's original-language text or its English translation.

    Versions are only ever added: the machine output, every investigator correction and every review stay readable."""

    __tablename__ = "statement_versions"
    __table_args__ = (UniqueConstraint("statement_id", "kind", "version", name="uq_statement_versions_number"),)

    case_id: Mapped[str] = mapped_column(ForeignKey("cases.id", ondelete="CASCADE"), index=True)
    statement_id: Mapped[str] = mapped_column(ForeignKey("statements.id", ondelete="CASCADE"), index=True)
    kind: Mapped[str] = mapped_column(String(20))  # original | translation
    version: Mapped[int] = mapped_column(Integer)
    text: Mapped[str] = mapped_column(Text)
    text_sha256: Mapped[str] = mapped_column(String(64))
    language: Mapped[str | None] = mapped_column(String(20))
    # machine:<provider> | extracted:<txt|pdf> | typed | investigator
    origin: Mapped[str] = mapped_column(String(80))
    reviewed: Mapped[bool] = mapped_column(Boolean, default=False)  # saved as the investigator-reviewed version
    source_sha256: Mapped[str | None] = mapped_column(String(64))  # translations: SHA-256 of the original text used
    note: Mapped[str | None] = mapped_column(String(500))
    created_by_id: Mapped[str | None] = mapped_column(ForeignKey("users.id", ondelete="SET NULL"))


class Claim(IdMixin, CreatedAtMixin, Base):
    """One structured claim extracted from a statement, linked back to its source text."""

    __tablename__ = "claims"

    case_id: Mapped[str] = mapped_column(ForeignKey("cases.id", ondelete="CASCADE"), index=True)
    statement_id: Mapped[str] = mapped_column(ForeignKey("statements.id", ondelete="CASCADE"), index=True)
    claim_code: Mapped[str] = mapped_column(String(20))  # e.g. CL-001 (unique within case)
    sequence: Mapped[int] = mapped_column(Integer, default=0)

    speaker: Mapped[str] = mapped_column(String(200))
    original_sentence: Mapped[str] = mapped_column(Text)
    normalized_claim: Mapped[str] = mapped_column(Text)
    subject: Mapped[str] = mapped_column(String(200))
    action: Mapped[str] = mapped_column(String(255))
    # arrival | departure | presence | absence | device_off | device_on | communication | no_communication | other
    event_type: Mapped[str] = mapped_column(String(30), default="other")
    polarity: Mapped[str] = mapped_column(String(10), default="affirmed")  # affirmed | negated
    location_text: Mapped[str | None] = mapped_column(String(255))
    location_id: Mapped[str | None] = mapped_column(ForeignKey("locations.id", ondelete="SET NULL"))
    counterpart_person_id: Mapped[str | None] = mapped_column(ForeignKey("persons.id", ondelete="SET NULL"))

    claim_date: Mapped[date | None] = mapped_column(Date)
    time_text: Mapped[str | None] = mapped_column(String(120))  # exact wording, e.g. "approximately 11:00 PM"
    time_start: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    time_end: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    # exact | approximate | after | before | range | unspecified
    time_precision: Mapped[str] = mapped_column(String(20), default="unspecified")

    entities: Mapped[list[dict[str, Any]]] = mapped_column(JSON, default=list)
    char_start: Mapped[int | None] = mapped_column(Integer)
    char_end: Mapped[int | None] = mapped_column(Integer)
    is_explicit: Mapped[bool] = mapped_column(Boolean, default=True)
    inferred_fields: Mapped[list[str]] = mapped_column(JSON, default=list)
    extraction_method: Mapped[str] = mapped_column(String(50))  # llm:openai | llm:gemini | demo_fallback | manual
    extraction_confidence: Mapped[float | None] = mapped_column(Float)

    # pending | accepted | rejected | edited
    review_status: Mapped[str] = mapped_column(String(20), default="pending", index=True)
    reviewed_by_id: Mapped[str | None] = mapped_column(ForeignKey("users.id", ondelete="SET NULL"))
    reviewed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow, onupdate=utcnow)

    statement: Mapped[Statement] = relationship(back_populates="claims")
