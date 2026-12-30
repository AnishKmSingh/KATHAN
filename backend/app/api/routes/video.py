"""AI Video Intelligence. The analysis itself runs in the video-worker; see app/services/video.py."""

from typing import Literal

from fastapi import APIRouter, File, Form, Query, Response, UploadFile
from fastapi.responses import FileResponse

from app.api.deps import DB, CurrentUser
from app.schemas.video import (
    AppearanceTrackOut,
    PlateReadOut,
    FaceReviewRequest,
    FaceReviewResult,
    FaceSearchOut,
    AppearanceOut,
    AppearancePage,
    ClipRequest,
    DetectionOut,
    JobOut,
    PlateSearchRequest,
    PlateSearchResults,
    ReviewRequest,
    StartAnalysis,
    TargetOut,
    TargetResults,
    TargetReviewOut,
    TargetReviewRequest,
    TargetSearchRequest,
    TargetUpdate,
    VideoOut,
    WorkerStatus,
)
from app.services import video as svc
from app.services import video_faces as faces
from app.services import video_targets as targets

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


@router.post("/jobs/{job_id}/faces", response_model=JobOut, status_code=201)
def index_faces(job_id: str, db: DB, user: CurrentUser) -> JobOut:
    """Queue face indexing (Find in CCTV) of a completed analysis; new analyses queue it automatically."""
    return svc.job_out(db, faces.start_face_index(db, user, job_id))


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


@router.get("/appearances/{appearance_id}/track", response_model=AppearanceTrackOut)
def appearance_track(appearance_id: str, db: DB, user: CurrentUser, face_id: int | None = None) -> AppearanceTrackOut:
    return svc.appearance_track(db, user, appearance_id, face_id)


@router.get("/appearances/{appearance_id}/image")
def image(appearance_id: str, db: DB, user: CurrentUser, kind: Literal["crop", "frame", "plate"] = "crop") -> FileResponse:
    return FileResponse(svc.image_path(db, user, appearance_id, kind), media_type="image/jpeg", headers=_PRIVATE)


@router.get("/appearances/{appearance_id}/plate-reads", response_model=list[PlateReadOut])
def plate_reads(appearance_id: str, db: DB, user: CurrentUser) -> list[PlateReadOut]:
    """Each frame's plate reading for one vehicle, with the quality measures used to choose the frames."""
    return svc.plate_reads(db, user, appearance_id)


@router.get("/plate-reads/{read_id}/image")
def plate_read_image(read_id: str, db: DB, user: CurrentUser) -> FileResponse:
    return FileResponse(svc.plate_read_image(db, user, read_id), media_type="image/jpeg", headers=_PRIVATE)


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


# ---- target search (stage 2) ---------------------------------------------------------------


@router.get("/cases/{case_id}/targets", response_model=list[TargetOut])
def list_targets(case_id: str, db: DB, user: CurrentUser) -> list[TargetOut]:
    return targets.list_targets(db, user, case_id)


@router.post("/cases/{case_id}/targets", response_model=TargetOut, status_code=201)
def create_target(
    case_id: str,
    db: DB,
    user: CurrentUser,
    kind: str = Form("vehicle"),
    title: str = Form(...),
    registration: str = Form(""),
    colour: str = Form(""),
    make_model: str = Form(""),
    notes: str = Form(""),
    permission_confirmed: bool = Form(False),
    photo: UploadFile | None = File(None),
) -> TargetOut:
    """Describe what to look for. The reference photograph (optional) is analysed by the video-worker."""
    target = targets.create_target(
        db, user, case_id, kind=kind, title=title, registration=registration, colour=colour, make_model=make_model, notes=notes,
        photo=photo.file if photo else None, filename=photo.filename if photo else None, permission_confirmed=permission_confirmed,
    )
    return targets.target_out(db, target)


@router.get("/targets/{target_id}", response_model=TargetOut)
def get_target(target_id: str, db: DB, user: CurrentUser) -> TargetOut:
    return targets.target_out(db, targets.get_target(db, user, target_id))


@router.patch("/targets/{target_id}", response_model=TargetOut)
def update_target(target_id: str, data: TargetUpdate, db: DB, user: CurrentUser) -> TargetOut:
    return targets.target_out(db, targets.update_target(db, user, target_id, data))


@router.post("/targets/{target_id}/photo", response_model=TargetOut)
def replace_target_photo(
    target_id: str, db: DB, user: CurrentUser, photo: UploadFile = File(...), permission_confirmed: bool = Form(False)
) -> TargetOut:
    return targets.target_out(db, targets.replace_photo(db, user, target_id, photo.file, photo.filename or "", permission_confirmed))


@router.delete("/targets/{target_id}", status_code=204)
def delete_target(target_id: str, db: DB, user: CurrentUser) -> Response:
    """Delete the target with its reference photograph and reviews (the audit log keeps the record)."""
    targets.delete_target(db, user, target_id)
    return Response(status_code=204)


@router.get("/targets/{target_id}/image")
def target_image(target_id: str, db: DB, user: CurrentUser, kind: Literal["reference", "object"] = "reference") -> FileResponse:
    return FileResponse(targets.target_image(db, user, target_id, kind), media_type="image/jpeg", headers=_PRIVATE)


@router.post("/targets/{target_id}/search", response_model=TargetResults)
def search_target(target_id: str, db: DB, user: CurrentUser, data: TargetSearchRequest | None = None) -> TargetResults:
    """Compare the target with every analysed vehicle: registration and appearance, reported separately."""
    return targets.search(db, user, target_id, data or TargetSearchRequest())


@router.post("/targets/{target_id}/reviews", response_model=TargetReviewOut | None)
def review_target_match(target_id: str, data: TargetReviewRequest, db: DB, user: CurrentUser) -> TargetReviewOut | None:
    return targets.review(db, user, target_id, data)


@router.post("/cases/{case_id}/plate-search", response_model=PlateSearchResults)
def plate_search(case_id: str, data: PlateSearchRequest, db: DB, user: CurrentUser) -> PlateSearchResults:
    """Find a registration number in the plates read in a case's analysed videos."""
    return targets.plate_search(db, user, case_id, data)


# ---- Find in CCTV (faces of the case's own people) ------------------------------------------------


@router.get("/persons/{person_id}/faces", response_model=FaceSearchOut)
def find_in_cctv(person_id: str, db: DB, user: CurrentUser) -> dict:
    """Possible moments this case person appears in the case's videos, ranked by face similarity. Never an identification."""
    return faces.search_person(db, user, person_id)


@router.post("/persons/{person_id}/faces/review", response_model=FaceReviewResult)
def review_face_moment(person_id: str, data: FaceReviewRequest, db: DB, user: CurrentUser) -> dict:
    return faces.review_moment(db, user, person_id, data.appearance_id, data.status, data.note, data.score)


@router.get("/faces/{face_id}/image")
def face_image(face_id: str, db: DB, user: CurrentUser) -> FileResponse:
    return FileResponse(faces.face_image(db, user, face_id), media_type="image/jpeg", headers=_PRIVATE)
