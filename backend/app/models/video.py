"""AI Video Intelligence: analysis jobs and what they found in CCTV video evidence.

Everything here is derived data. The original video stays an EvidenceItem, stored once and never
modified; a job reads it and writes its results (and derived images, playable copies and clips)
separately. A tracking ID only follows one object through one analysis run. It is never an identity.
"""

from datetime import datetime
from typing import Any

from sqlalchemy import JSON, BigInteger, Boolean, DateTime, Float, ForeignKey, Index, Integer, String, Text
from sqlalchemy.orm import Mapped, mapped_column

from app.db.base import Base, CreatedAtMixin, IdMixin


class VideoJob(IdMixin, CreatedAtMixin, Base):
    """One run of the video-worker on one video: an analysis, or the extraction of a clip."""

    __tablename__ = "video_jobs"
    __table_args__ = (Index("ix_video_jobs_status_created", "status", "created_at"),)

    case_id: Mapped[str] = mapped_column(ForeignKey("cases.id", ondelete="CASCADE"), index=True)
    evidence_item_id: Mapped[str] = mapped_column(ForeignKey("evidence_items.id", ondelete="CASCADE"), index=True)
    kind: Mapped[str] = mapped_column(String(20), default="analysis")  # analysis | clip
    # queued | running | completed | failed | cancelled
    status: Mapped[str] = mapped_column(String(20), default="queued")
    stage: Mapped[str] = mapped_column(String(40), default="queued")
    requested_by_id: Mapped[str | None] = mapped_column(ForeignKey("users.id", ondelete="SET NULL"))
    settings: Mapped[dict[str, Any]] = mapped_column(JSON, default=dict)  # model, sampling, thresholds used
    params: Mapped[dict[str, Any]] = mapped_column(JSON, default=dict)  # clip: start, end, appearance
    cancel_requested: Mapped[bool] = mapped_column(Boolean, default=False)

    # What ffprobe read from the file: duration, resolution, frame rate, codec, file creation time...
    video_info: Mapped[dict[str, Any] | None] = mapped_column(JSON)
    frames_total: Mapped[int | None] = mapped_column(Integer)  # as reported by the file; may be an estimate
    frames_read: Mapped[int] = mapped_column(Integer, default=0)
    frames_analysed: Mapped[int] = mapped_column(Integer, default=0)
    progress_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))

    worker: Mapped[str | None] = mapped_column(String(100))
    heartbeat_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    attempts: Mapped[int] = mapped_column(Integer, default=0)
    started_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    finished_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    error: Mapped[str | None] = mapped_column(Text)

    # The hash recorded when the video was uploaded, and whether the stored file still matched it
    # when the worker started and when it finished.
    source_sha256: Mapped[str] = mapped_column(String(64))
    hash_before_ok: Mapped[bool | None] = mapped_column(Boolean)
    hash_after_ok: Mapped[bool | None] = mapped_column(Boolean)

    stats: Mapped[dict[str, Any]] = mapped_column(JSON, default=dict)  # measured performance (benchmark)
    playback_path: Mapped[str | None] = mapped_column(String(500))  # browser-playable copy, when the original is not
    output_path: Mapped[str | None] = mapped_column(String(500))  # clip file
    output_sha256: Mapped[str | None] = mapped_column(String(64))


class VideoAppearance(IdMixin, Base):
    """One continuous stretch of time in which one tracked object was visible."""

    __tablename__ = "video_appearances"
    __table_args__ = (
        Index("ix_video_appearances_job_category_start", "job_id", "category", "start_seconds"),
        Index("ix_video_appearances_job_track", "job_id", "track_id"),
    )

    job_id: Mapped[str] = mapped_column(ForeignKey("video_jobs.id", ondelete="CASCADE"))
    case_id: Mapped[str] = mapped_column(ForeignKey("cases.id", ondelete="CASCADE"), index=True)
    evidence_item_id: Mapped[str] = mapped_column(ForeignKey("evidence_items.id", ondelete="CASCADE"), index=True)
    number: Mapped[int] = mapped_column(Integer)  # 1, 2, 3... in order of first appearance
    track_id: Mapped[int] = mapped_column(Integer)  # tracker's ID, valid within this job only
    category: Mapped[str] = mapped_column(String(20))  # person | vehicle
    label: Mapped[str] = mapped_column(String(40))  # person | car | motorcycle | bus | truck | bicycle

    start_seconds: Mapped[float] = mapped_column(Float)  # offset from the start of the video
    end_seconds: Mapped[float] = mapped_column(Float)
    start_frame: Mapped[int] = mapped_column(Integer)
    end_frame: Mapped[int] = mapped_column(Integer)
    detection_count: Mapped[int] = mapped_column(Integer)
    max_confidence: Mapped[float] = mapped_column(Float)
    mean_confidence: Mapped[float] = mapped_column(Float)
    best_frame: Mapped[int] = mapped_column(Integer)
    best_seconds: Mapped[float] = mapped_column(Float)
    best_box: Mapped[list[float]] = mapped_column(JSON)  # x1, y1, x2, y2 in pixels of the original frame
    crop_path: Mapped[str | None] = mapped_column(String(500))
    frame_path: Mapped[str | None] = mapped_column(String(500))

    # unreviewed | confirmed | rejected | needs_review. History is in the audit log.
    review_status: Mapped[str] = mapped_column(String(20), default="unreviewed")
    reviewed_by_id: Mapped[str | None] = mapped_column(ForeignKey("users.id", ondelete="SET NULL"))
    reviewed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    review_note: Mapped[str | None] = mapped_column(Text)


class VideoDetection(Base):
    """One bounding box in one analysed frame."""

    __tablename__ = "video_detections"
    __table_args__ = (Index("ix_video_detections_job_seconds", "job_id", "seconds"),)

    id: Mapped[int] = mapped_column(BigInteger, primary_key=True, autoincrement=True)
    job_id: Mapped[str] = mapped_column(ForeignKey("video_jobs.id", ondelete="CASCADE"))
    appearance_id: Mapped[str] = mapped_column(ForeignKey("video_appearances.id", ondelete="CASCADE"), index=True)
    track_id: Mapped[int] = mapped_column(Integer)
    frame_number: Mapped[int] = mapped_column(Integer)  # 0-based index of the frame in the video
    seconds: Mapped[float] = mapped_column(Float)  # that frame's time from the start of the video
    label: Mapped[str] = mapped_column(String(40))
    confidence: Mapped[float] = mapped_column(Float)
    x1: Mapped[float] = mapped_column(Float)
    y1: Mapped[float] = mapped_column(Float)
    x2: Mapped[float] = mapped_column(Float)
    y2: Mapped[float] = mapped_column(Float)


class VideoWorkerStatus(Base):
    """Each running video-worker reports here, so the app can say whether analysis is available."""

    __tablename__ = "video_workers"

    name: Mapped[str] = mapped_column(String(100), primary_key=True)
    started_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    last_seen: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    details: Mapped[dict[str, Any]] = mapped_column(JSON, default=dict)  # device, model, library versions
