"""AI Video Intelligence. The analysis itself runs in the video-worker; see app/services/video.py."""

from typing import Literal

from fastapi import APIRouter, Query
from fastapi.responses import FileResponse

from app.api.deps import DB, CurrentUser
from app.schemas.video import (
    AppearanceOut,
    AppearancePage,
    ClipRequest,
    DetectionOut,
    JobOut,
    ReviewRequest,
    StartAnalysis,
    VideoOut,
    WorkerStatus,
)
from app.services import video as svc

router = APIRouter(prefix="/video", tags=["ai video intelligence"])
_PRIVATE = {"Cache-Control": "private, no-store", "X-Content-Type-Options": "nosniff"}


@router.get("/worker", response_model=WorkerStatus)
def worker(db: DB, user: CurrentUser) -> WorkerStatus:  # noqa: ARG001 - signed-in users only
    return svc.worker_status(db)


@router.get("/cases/{case_id}/videos", response_model=list[VideoOut])
def videos(case_id: str, db: DB, user: CurrentUser) -> list[VideoOut]:
    return svc.list_videos(db, user, case_id)


@router.post("/videos/{item_id}/analyse", response_model=JobOut, status_code=201)
def start(item_id: str, db: DB, user: CurrentUser, data: StartAnalysis | None = None) -> JobOut:
    """Queue an analysis of one video evidence item for the video-worker."""
    return svc.job_out(db, svc.start_analysis(db, user, item_id, data or StartAnalysis()))


@router.get("/jobs/{job_id}", response_model=JobOut)
def job(job_id: str, db: DB, user: CurrentUser) -> JobOut:
    return svc.job_out(db, svc.get_job(db, user, job_id))


@router.post("/jobs/{job_id}/cancel", response_model=JobOut)
def cancel(job_id: str, db: DB, user: CurrentUser) -> JobOut:
    return svc.job_out(db, svc.cancel(db, user, job_id))


@router.get("/jobs/{job_id}/appearances", response_model=AppearancePage)
def appearances(
    job_id: str,
    db: DB,
    user: CurrentUser,
    category: str | None = None,
    label: str | None = None,
    start: float | None = Query(default=None, ge=0),
    end: float | None = Query(default=None, ge=0),
    min_confidence: float = Query(default=0, ge=0, le=1),
    review_status: Literal["unreviewed", "confirmed", "rejected", "needs_review"] | None = None,
    sort: Literal["time", "confidence", "duration"] = "time",
    limit: int = Query(default=60, ge=1, le=500),
    offset: int = Query(default=0, ge=0),
) -> AppearancePage:
    """Search what the analysis found: people, or vehicles of one type, in a time range."""
    return svc.search(
        db, user, job_id, category=category, label=label, start=start, end=end, min_confidence=min_confidence,
        review_status=review_status, sort=sort, limit=limit, offset=offset,
    )


@router.get("/jobs/{job_id}/detections", response_model=list[DetectionOut])
def detections(
    job_id: str, db: DB, user: CurrentUser, start: float = Query(ge=0), end: float = Query(ge=0), appearance_id: str | None = None
) -> list[DetectionOut]:
    return svc.detections(db, user, job_id, start, end, appearance_id)


@router.get("/jobs/{job_id}/clip")
def download_clip(job_id: str, db: DB, user: CurrentUser) -> FileResponse:
    path, filename = svc.clip_file(db, user, job_id)
    return FileResponse(path, media_type="video/mp4", filename=filename, headers=_PRIVATE)


@router.get("/appearances/{appearance_id}", response_model=AppearanceOut)
def appearance(appearance_id: str, db: DB, user: CurrentUser) -> AppearanceOut:
    return svc.appearance_out(db, svc.get_appearance(db, user, appearance_id))


@router.get("/appearances/{appearance_id}/image")
def image(appearance_id: str, db: DB, user: CurrentUser, kind: Literal["crop", "frame"] = "crop") -> FileResponse:
    return FileResponse(svc.image_path(db, user, appearance_id, kind), media_type="image/jpeg", headers=_PRIVATE)


@router.get("/appearances/{appearance_id}/reviews")
def reviews(appearance_id: str, db: DB, user: CurrentUser) -> list[dict]:
    return svc.review_history(db, user, appearance_id)


@router.post("/appearances/{appearance_id}/review", response_model=AppearanceOut)
def review(appearance_id: str, data: ReviewRequest, db: DB, user: CurrentUser) -> AppearanceOut:
    return svc.appearance_out(db, svc.review(db, user, appearance_id, data))


@router.post("/appearances/{appearance_id}/clip", response_model=JobOut, status_code=201)
def clip(appearance_id: str, db: DB, user: CurrentUser, data: ClipRequest | None = None) -> JobOut:
    """Queue a short clip around the appearance: a new MP4 file; the original is not changed."""
    return svc.job_out(db, svc.request_clip(db, user, appearance_id, data or ClipRequest()))
