from datetime import datetime
from typing import Any

from sqlalchemy import JSON, BigInteger, Boolean, DateTime, Float, ForeignKey, Integer, String, Text, UniqueConstraint, true
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.db.base import Base, CreatedAtMixin, IdMixin


class EvidenceItem(IdMixin, CreatedAtMixin, Base):
    """An uploaded evidence file. The original bytes are stored once and never modified."""

    __tablename__ = "evidence_items"
    __table_args__ = (UniqueConstraint("case_id", "evidence_code", "version"),)

    case_id: Mapped[str] = mapped_column(ForeignKey("cases.id", ondelete="CASCADE"), index=True)
    evidence_code: Mapped[str] = mapped_column(String(20))  # e.g. EV-001 (one item; its versions share it)
    # Replacing a file adds a row with the next version. The earlier row, its file, hash, records and
    # custody history stay exactly as they were; it is only no longer current.
    version: Mapped[int] = mapped_column(Integer, default=1, server_default="1")
    approval_status: Mapped[str] = mapped_column(String(10), default="approved", server_default="approved")
    is_current: Mapped[bool] = mapped_column(Boolean, default=True, server_default=true())
    category: Mapped[str] = mapped_column(String(30), index=True)  # gps | call | wifi | device | cctv | video | other
    title: Mapped[str] = mapped_column(String(255))
    source_description: Mapped[str] = mapped_column(Text, default="")

    original_filename: Mapped[str] = mapped_column(String(255))
    stored_path: Mapped[str] = mapped_column(String(500))
    file_type: Mapped[str] = mapped_column(String(20))  # csv | json | txt | pdf | mp4 | mp3 | mpeg | mpga
    mime_type: Mapped[str | None] = mapped_column(String(120))
    file_size: Mapped[int] = mapped_column(BigInteger)
    sha256: Mapped[str] = mapped_column(String(64), index=True)

    # pending | processed | partially_processed | stored_only | failed
    processing_status: Mapped[str] = mapped_column(String(30), default="pending")
    processing_notes: Mapped[list[str]] = mapped_column(JSON, default=list)
    record_count: Mapped[int] = mapped_column(Integer, default=0)
    rejected_row_count: Mapped[int] = mapped_column(Integer, default=0)
    earliest_timestamp: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    latest_timestamp: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    # Entered by an investigator; the two above are read from the file and are what the analysis uses.
    period_from: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    period_to: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    text_preview: Mapped[str | None] = mapped_column(Text)

    # Optional details of a video recording, as entered by the investigator.
    camera_id: Mapped[str | None] = mapped_column(String(100))
    camera_location: Mapped[str | None] = mapped_column(String(255))
    recording_started_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))

    is_synthetic: Mapped[bool] = mapped_column(Boolean, default=False)
    uploaded_by_id: Mapped[str | None] = mapped_column(ForeignKey("users.id", ondelete="SET NULL"))

    records: Mapped[list["EvidenceRecord"]] = relationship(
        back_populates="item", cascade="all, delete-orphan", order_by="EvidenceRecord.row_index"
    )

    @property
    def label(self) -> str:
        """The code as cited elsewhere. Findings made before a replacement still cite the earlier version."""
        if self.approval_status != "approved":
            return f"{self.evidence_code} ({self.approval_status})"
        if not self.is_current:
            return f"{self.evidence_code} v{self.version} (replaced)"
        return self.evidence_code if self.version == 1 else f"{self.evidence_code} v{self.version}"


class EvidenceRecord(IdMixin, Base):
    """One parsed row of a structured evidence file, with the untouched original row in `raw`."""

    __tablename__ = "evidence_records"

    evidence_item_id: Mapped[str] = mapped_column(ForeignKey("evidence_items.id", ondelete="CASCADE"), index=True)
    case_id: Mapped[str] = mapped_column(ForeignKey("cases.id", ondelete="CASCADE"), index=True)
    row_index: Mapped[int] = mapped_column(Integer)  # 1-based row number in the source file
    # location | call | sms | wifi | device_event | cctv
    record_type: Mapped[str] = mapped_column(String(30), index=True)
    timestamp: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), index=True)
    timestamp_text: Mapped[str | None] = mapped_column(String(100))  # exact value as written in the source

    device_id: Mapped[str | None] = mapped_column(String(100), index=True)
    phone_from: Mapped[str | None] = mapped_column(String(50))
    phone_to: Mapped[str | None] = mapped_column(String(50))
    direction: Mapped[str | None] = mapped_column(String(20))
    duration_seconds: Mapped[int | None] = mapped_column(Integer)
    latitude: Mapped[float | None] = mapped_column(Float)
    longitude: Mapped[float | None] = mapped_column(Float)
    accuracy_m: Mapped[float | None] = mapped_column(Float)
    location_label: Mapped[str | None] = mapped_column(String(255))
    # Set only on investigator-confirmed CCTV sightings (Find in CCTV): the case person the investigator confirmed.
    person_id: Mapped[str | None] = mapped_column(ForeignKey("persons.id", ondelete="SET NULL"), index=True)
    event: Mapped[str | None] = mapped_column(String(100))
    description: Mapped[str | None] = mapped_column(Text)

    raw: Mapped[dict[str, Any]] = mapped_column(JSON, default=dict)
    parse_warnings: Mapped[list[str]] = mapped_column(JSON, default=list)

    item: Mapped[EvidenceItem] = relationship(back_populates="records")


class EvidenceNotification(IdMixin, CreatedAtMixin, Base):
    __tablename__ = "evidence_notifications"

    item_id: Mapped[str] = mapped_column(ForeignKey("evidence_items.id", ondelete="CASCADE"))
    user_id: Mapped[str] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"), index=True)
    message: Mapped[str] = mapped_column(Text)
    read_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
