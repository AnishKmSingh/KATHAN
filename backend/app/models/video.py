"""AI Video Intelligence: analysis jobs and what they found in CCTV video evidence.

Everything here is derived data. The original video stays an EvidenceItem, stored once and never
modified; a job reads it and writes its results (and derived images, playable copies and clips)
separately. A tracking ID only follows one object through one analysis run. It is never an identity.
"""

from datetime import datetime
from typing import Any

from sqlalchemy import JSON, BigInteger, Boolean, DateTime, Float, ForeignKey, Index, Integer, LargeBinary, String, Text, UniqueConstraint
from sqlalchemy.orm import Mapped, mapped_column

from app.db.base import Base, CreatedAtMixin, IdMixin


class VideoJob(IdMixin, CreatedAtMixin, Base):
    """One run of the video-worker on one video: an analysis, or the extraction of a clip."""

    __tablename__ = "video_jobs"
    __table_args__ = (Index("ix_video_jobs_status_created", "status", "created_at"),)

    case_id: Mapped[str] = mapped_column(ForeignKey("cases.id", ondelete="CASCADE"), index=True)
    evidence_item_id: Mapped[str] = mapped_column(ForeignKey("evidence_items.id", ondelete="CASCADE"), index=True)
    kind: Mapped[str] = mapped_column(String(20), default="analysis")  # analysis | clip | faces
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

    # Recognition (vehicles). All empty when the analysis ran without it (stage 1 analyses).
    # plate_status: read | uncertain | partial | none (no plate found or nothing legible) | NULL (not attempted)
    plate_status: Mapped[str | None] = mapped_column(String(12))
    plate_text: Mapped[str | None] = mapped_column(String(16), index=True)  # normalised, e.g. DL8CAF1234
    plate_partial: Mapped[str | None] = mapped_column(String(24))  # legible fragment when no full reading fitted a format
    plate_confidence: Mapped[float | None] = mapped_column(Float)  # mean OCR score of the agreeing reads (not accuracy)
    plate_support: Mapped[int | None] = mapped_column(Integer)  # frames whose reading agreed
    plate_reads: Mapped[int | None] = mapped_column(Integer)  # plate reads in total
    plate_corrections: Mapped[int | None] = mapped_column(Integer)  # characters changed to fit the format
    plate_alternatives: Mapped[list[str] | None] = mapped_column(JSON)
    plate_seconds: Mapped[float | None] = mapped_column(Float)  # when the shown plate crop was taken
    plate_crop_path: Mapped[str | None] = mapped_column(String(500))
    # Multi-frame evidence (app.video.plates.fuse). NULL for analyses made before it existed.
    plate_evidence: Mapped[str | None] = mapped_column(String(16))  # high | possible | uncertain | insufficient
    plate_masked: Mapped[str | None] = mapped_column(String(16))  # fused reading, '?' where frames did not agree
    plate_frames: Mapped[int | None] = mapped_column(Integer)  # frames whose reading was combined
    plate_frames_with_plate: Mapped[int | None] = mapped_column(Integer)  # frames in which any plate text was read
    plate_agreement: Mapped[float | None] = mapped_column(Float)  # weakest character's share of the vote (0-1)
    plate_characters: Mapped[list[dict] | None] = mapped_column(JSON)  # per position: char, share, frames, votes, agreed
    plate_detector_confidence: Mapped[float | None] = mapped_column(Float)  # mean plate-detector score of the OCR'd plates
    plate_recovered: Mapped[bool | None] = mapped_column(Boolean)  # assembled from characters agreed across frames
    colour: Mapped[str | None] = mapped_column(String(20))
    colour_share: Mapped[float | None] = mapped_column(Float)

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


class VideoPlateRead(Base):
    """One OCR read of a number plate in one frame (several per vehicle; the appearance holds the consensus)."""

    __tablename__ = "video_plate_reads"

    id: Mapped[int] = mapped_column(BigInteger, primary_key=True, autoincrement=True)
    job_id: Mapped[str] = mapped_column(ForeignKey("video_jobs.id", ondelete="CASCADE"), index=True)
    appearance_id: Mapped[str] = mapped_column(ForeignKey("video_appearances.id", ondelete="CASCADE"), index=True)
    frame_number: Mapped[int] = mapped_column(Integer)
    seconds: Mapped[float] = mapped_column(Float)
    raw: Mapped[str] = mapped_column(String(120))  # exactly what the OCR returned
    text: Mapped[str | None] = mapped_column(String(16))  # after format check / corrections, if it fitted
    corrections: Mapped[int | None] = mapped_column(Integer)
    ocr_confidence: Mapped[float] = mapped_column(Float)
    detector_confidence: Mapped[float] = mapped_column(Float)
    sharpness: Mapped[float | None] = mapped_column(Float)  # Laplacian variance of the plate at 48 px high
    contrast: Mapped[float | None] = mapped_column(Float)  # grey-level standard deviation of the plate
    quality: Mapped[float | None] = mapped_column(Float)  # ranking used to choose which frames to OCR
    variant: Mapped[str | None] = mapped_column(String(20))  # plain | rec_only | enhanced...
    used: Mapped[bool | None] = mapped_column(Boolean)  # combined into the multi-frame reading
    crop_path: Mapped[str | None] = mapped_column(String(500))  # this frame's plate image


class VideoEmbedding(Base):
    """An appearance fingerprint: a vector from an image model, for finding similar-looking objects."""

    __tablename__ = "video_embeddings"

    id: Mapped[int] = mapped_column(BigInteger, primary_key=True, autoincrement=True)
    job_id: Mapped[str] = mapped_column(ForeignKey("video_jobs.id", ondelete="CASCADE"), index=True)
    appearance_id: Mapped[str] = mapped_column(ForeignKey("video_appearances.id", ondelete="CASCADE"), index=True)
    model: Mapped[str] = mapped_column(String(40))
    frame_number: Mapped[int] = mapped_column(Integer)
    seconds: Mapped[float] = mapped_column(Float)
    vector: Mapped[bytes] = mapped_column(LargeBinary)  # float32, unit length


class VideoTarget(IdMixin, CreatedAtMixin, Base):
    """What an investigator is looking for in a case's CCTV: a vehicle, person or object.

    A reference photograph is optional. It is stored as a cleaned copy (no metadata) under the
    case, served only to case members, and deleted with the target. Results are possible matches
    for an investigator to review; a target is never matched automatically.
    """

    __tablename__ = "video_targets"

    case_id: Mapped[str] = mapped_column(ForeignKey("cases.id", ondelete="CASCADE"), index=True)
    kind: Mapped[str] = mapped_column(String(20))  # vehicle | person | object
    title: Mapped[str] = mapped_column(String(200))
    registration: Mapped[str | None] = mapped_column(String(16))  # normalised; '?' for unknown characters
    colour: Mapped[str | None] = mapped_column(String(20))
    make_model: Mapped[str | None] = mapped_column(String(120))  # for the investigator; not used for matching
    notes: Mapped[str | None] = mapped_column(Text)
    created_by_id: Mapped[str | None] = mapped_column(ForeignKey("users.id", ondelete="SET NULL"))
    updated_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))

    # The reference photograph and what the worker found in it.
    # reference_status: none | pending | ready | failed
    reference_status: Mapped[str] = mapped_column(String(12), default="none")
    reference_path: Mapped[str | None] = mapped_column(String(500))
    reference_sha256: Mapped[str | None] = mapped_column(String(64))
    reference_filename: Mapped[str | None] = mapped_column(String(255))
    reference_error: Mapped[str | None] = mapped_column(Text)
    reference_crop_path: Mapped[str | None] = mapped_column(String(500))
    reference_box: Mapped[list[float] | None] = mapped_column(JSON)  # the object used, in the photo's pixels
    reference_label: Mapped[str | None] = mapped_column(String(40))  # what the detector saw there (car, truck...)
    reference_plate: Mapped[str | None] = mapped_column(String(16))  # plate read in the photo, a suggestion only
    reference_colour: Mapped[str | None] = mapped_column(String(20))
    reference_model: Mapped[str | None] = mapped_column(String(40))
    reference_vector: Mapped[bytes | None] = mapped_column(LargeBinary)
    reference_processed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))


class VideoTargetReview(IdMixin, Base):
    """An investigator's decision on whether one appearance is the target."""

    __tablename__ = "video_target_reviews"
    __table_args__ = (UniqueConstraint("target_id", "appearance_id", name="uq_video_target_reviews_target_appearance"),)

    target_id: Mapped[str] = mapped_column(ForeignKey("video_targets.id", ondelete="CASCADE"), index=True)
    appearance_id: Mapped[str] = mapped_column(ForeignKey("video_appearances.id", ondelete="CASCADE"), index=True)
    status: Mapped[str] = mapped_column(String(20))  # confirmed | rejected | needs_review
    note: Mapped[str | None] = mapped_column(Text)
    reviewed_by_id: Mapped[str | None] = mapped_column(ForeignKey("users.id", ondelete="SET NULL"))
    reviewed_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))


class VideoWorkerStatus(Base):
    """Each running video-worker reports here, so the app can say whether analysis is available."""

    __tablename__ = "video_workers"

    name: Mapped[str] = mapped_column(String(100), primary_key=True)
    started_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    last_seen: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    details: Mapped[dict[str, Any]] = mapped_column(JSON, default=dict)  # device, model, library versions


# ---- faces ("Find in CCTV" for people registered in the case) --------------------------------


class VideoFace(Base):
    """One of the best faces of a tracked person, found by a face-indexing job.

    A face vector is only compared with the photographs of people registered in the same case.
    It is never used to name anyone on its own.
    """

    __tablename__ = "video_faces"

    id: Mapped[int] = mapped_column(BigInteger, primary_key=True, autoincrement=True)
    job_id: Mapped[str] = mapped_column(ForeignKey("video_jobs.id", ondelete="CASCADE"), index=True)  # the face-indexing job
    appearance_id: Mapped[str] = mapped_column(ForeignKey("video_appearances.id", ondelete="CASCADE"), index=True)
    frame_number: Mapped[int] = mapped_column(Integer)
    seconds: Mapped[float] = mapped_column(Float)
    box: Mapped[list[float]] = mapped_column(JSON)  # x1, y1, x2, y2 of the face in the original frame
    width_px: Mapped[float] = mapped_column(Float)  # face width in the original frame
    detector_score: Mapped[float] = mapped_column(Float)
    frontal: Mapped[float] = mapped_column(Float)  # 0..1 from the landmarks
    sharpness: Mapped[float] = mapped_column(Float)
    quality: Mapped[float] = mapped_column(Float)  # 0..1: size, frontal, sharpness
    model: Mapped[str] = mapped_column(String(40))
    vector: Mapped[bytes] = mapped_column(LargeBinary)  # float32, unit length
    crop_path: Mapped[str | None] = mapped_column(String(500))


class VideoFaceTrack(Base):
    """What face indexing found for one tracked person: also recorded when no usable face was seen."""

    __tablename__ = "video_face_tracks"
    __table_args__ = (UniqueConstraint("job_id", "appearance_id", name="uq_video_face_tracks_job_appearance"),)

    id: Mapped[int] = mapped_column(BigInteger, primary_key=True, autoincrement=True)
    job_id: Mapped[str] = mapped_column(ForeignKey("video_jobs.id", ondelete="CASCADE"), index=True)
    appearance_id: Mapped[str] = mapped_column(ForeignKey("video_appearances.id", ondelete="CASCADE"), index=True)
    frames_checked: Mapped[int] = mapped_column(Integer)
    faces_found: Mapped[int] = mapped_column(Integer)  # faces detected, usable or not
    faces_too_small: Mapped[int] = mapped_column(Integer)  # narrower than the minimum: not used
    faces_kept: Mapped[int] = mapped_column(Integer)  # usable faces stored (at most the configured number)
    largest_face_px: Mapped[float] = mapped_column(Float, default=0.0)


class PersonFaceReference(IdMixin, CreatedAtMixin, Base):
    """The face found in a case person's profile photograph, for "Find in CCTV" in that case only.

    Made by the video-worker (which has the face models) whenever the photograph is added or
    replaced; deleted with the photograph or the person.
    """

    __tablename__ = "person_face_references"

    case_id: Mapped[str] = mapped_column(ForeignKey("cases.id", ondelete="CASCADE"), index=True)
    person_id: Mapped[str] = mapped_column(ForeignKey("persons.id", ondelete="CASCADE"), unique=True)
    photo_sha256: Mapped[str] = mapped_column(String(64))  # the photograph this was made from
    status: Mapped[str] = mapped_column(String(12), default="pending")  # pending | ready | failed
    error: Mapped[str | None] = mapped_column(Text)
    faces_in_photo: Mapped[int | None] = mapped_column(Integer)  # the largest is used
    face_box: Mapped[list[float] | None] = mapped_column(JSON)
    face_width_px: Mapped[float | None] = mapped_column(Float)
    quality: Mapped[float | None] = mapped_column(Float)
    model: Mapped[str | None] = mapped_column(String(40))
    vector: Mapped[bytes | None] = mapped_column(LargeBinary)
    crop_path: Mapped[str | None] = mapped_column(String(500))
    processed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))


class VideoFaceReview(IdMixin, Base):
    """An investigator's decision on whether a tracked person in the video is a case person (Find in CCTV)."""

    __tablename__ = "video_face_reviews"
    __table_args__ = (UniqueConstraint("person_id", "appearance_id", name="uq_video_face_reviews_person_appearance"),)

    case_id: Mapped[str] = mapped_column(ForeignKey("cases.id", ondelete="CASCADE"), index=True)
    person_id: Mapped[str] = mapped_column(ForeignKey("persons.id", ondelete="CASCADE"), index=True)
    appearance_id: Mapped[str] = mapped_column(ForeignKey("video_appearances.id", ondelete="CASCADE"), index=True)
    status: Mapped[str] = mapped_column(String(20))  # confirmed | rejected | needs_review
    note: Mapped[str | None] = mapped_column(Text)
    score: Mapped[float | None] = mapped_column(Float)  # the face similarity shown when the decision was made
    reviewed_by_id: Mapped[str | None] = mapped_column(ForeignKey("users.id", ondelete="SET NULL"))
    reviewed_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
