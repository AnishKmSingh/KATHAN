"""Target search: find possible appearances of a particular vehicle in a case's analysed CCTV.

An investigator describes the target: a reference photograph, a registration number, a colour.
Each analysed vehicle appearance is compared in two independent ways, kept apart in the results:

- registration: the plate the analysis read on that vehicle, against the registration entered
  (exact / close / partial, see app.video.plates.match);
- appearance: how alike the vehicle looks to the reference photograph (cosine similarity of
  DINOv2 fingerprints). Similar-looking is not the same vehicle: many cars share a model and colour.

Nothing is decided automatically. Every result is a possible match until an investigator confirms
or rejects it, and that decision is recorded (and audited) per target.

Reference photographs are personal data when they show people, and can be sensitive for vehicles
too. They are stored as cleaned copies under the case, served only to case members, and deleted
with the target.
"""

import uuid
from pathlib import Path
from typing import BinaryIO

import numpy as np
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.core.errors import NotFoundError, ValidationFailed
from app.db.base import utcnow
from app.models import EvidenceItem, User, VideoAppearance, VideoEmbedding, VideoJob, VideoTarget, VideoTargetReview
from app.schemas.video import (
    PlateSearchRequest,
    PlateSearchResults,
    TargetMatch,
    TargetOut,
    TargetResults,
    TargetReviewOut,
    TargetReviewRequest,
    TargetSearchRequest,
    TargetUpdate,
    VideoRef,
)
from app.services import access, audit, photos, storage
from app.services import video as video_svc
from app.video import plates

TARGET_NOT_FOUND = "Target not found."
AVAILABLE_KINDS = ("vehicle",)  # person and object targets are the next stages
COLOURS = ("white", "silver/grey", "black/dark", "red", "orange", "yellow", "green", "blue", "brown")

# Bands for the appearance similarity, measured on real CCTV (see VIDEO_INTELLIGENCE.md, target
# search benchmark). They describe how alike two pictures look to the model, not a probability.
# Calibrated on VIRAT Ground 2.0 (4 videos, 22 Dec 2026): at >= 0.80 only 28% of pairs were the same
# vehicle, at >= 0.70 16%. Bands rank possible matches for review; they never indicate identity.
HIGH_SIMILARITY = 0.80
MEDIUM_SIMILARITY = 0.70


def _band(similarity: float) -> str:
    return "high" if similarity >= HIGH_SIMILARITY else "medium" if similarity >= MEDIUM_SIMILARITY else "low"


def _clean_registration(text: str | None) -> str | None:
    value = plates.normalise_query(text or "")
    if not value:
        return None
    if len(value) < 4:
        raise ValidationFailed("Enter at least 4 characters of the registration number (use ? for a character you do not know).")
    if len(value) > 16:
        raise ValidationFailed("A registration number has at most 16 characters.")
    return value


def _clean_colour(colour: str | None) -> str | None:
    colour = (colour or "").strip().lower() or None
    if colour and colour not in COLOURS:
        raise ValidationFailed(f"Choose a colour from: {', '.join(COLOURS)}.")
    return colour


# ---- targets -----------------------------------------------------------------------------


def get_target(db: Session, user: User, target_id: str, role: str = "viewer") -> VideoTarget:
    target = db.get(VideoTarget, target_id)
    if not target:
        raise NotFoundError(TARGET_NOT_FOUND)
    access.require(db, user, target.case_id, role, not_found=TARGET_NOT_FOUND)
    return target


def target_out(db: Session, t: VideoTarget) -> TargetOut:
    out = TargetOut.model_validate(t)
    out.registration_display = plates.display(t.registration) if t.registration else None
    out.created_by_name = video_svc._name(db, t.created_by_id)  # noqa: SLF001
    out.has_reference = bool(t.reference_path)
    out.has_reference_object = bool(t.reference_crop_path)
    counts = dict(db.execute(
        select(VideoTargetReview.status, func.count()).where(VideoTargetReview.target_id == t.id).group_by(VideoTargetReview.status)
    ).all())
    out.confirmed, out.rejected = counts.get("confirmed", 0), counts.get("rejected", 0)
    return out


def list_targets(db: Session, user: User, case_id: str) -> list[TargetOut]:
    access.require(db, user, case_id)
    rows = db.scalars(select(VideoTarget).where(VideoTarget.case_id == case_id).order_by(VideoTarget.created_at.desc()))
    return [target_out(db, t) for t in rows]


def _store_photo(db: Session, target: VideoTarget, stream: BinaryIO, filename: str) -> str:
    ext = storage.file_extension(filename)
    if ext not in photos.ALLOWED_EXTENSIONS:
        raise ValidationFailed(f"File type '.{ext or '?'}' is not supported. Use JPG, JPEG, PNG or WEBP.")
    from app.core.config import get_settings

    cleaned = photos.clean_photo(photos._read_limited(stream, get_settings().max_photo_mb * 1024 * 1024))  # noqa: SLF001
    relative = f"cases/{target.case_id}/video_targets/{target.id}/reference_{uuid.uuid4().hex[:8]}.jpg"
    _, sha = storage.save_bytes(cleaned, relative)
    target.reference_path, target.reference_sha256 = relative, sha
    target.reference_filename = storage.safe_filename(filename)
    target.reference_status, target.reference_error = "pending", None
    target.reference_vector = target.reference_model = target.reference_box = target.reference_label = None
    target.reference_plate = target.reference_colour = target.reference_crop_path = target.reference_processed_at = None
    return sha


def _remove_files(target: VideoTarget) -> None:
    for rel in (target.reference_path, target.reference_crop_path):
        if rel:
            storage.delete_file(rel)


def create_target(
    db: Session, user: User, case_id: str, *, kind: str, title: str, registration: str | None, colour: str | None,
    make_model: str | None, notes: str | None, photo: BinaryIO | None, filename: str | None, permission_confirmed: bool,
) -> VideoTarget:
    access.require(db, user, case_id, "analyst")
    if kind not in AVAILABLE_KINDS:
        raise ValidationFailed("Target search is available for vehicles. Person and object targets are the next stages.")
    title = (title or "").strip()
    if not title:
        raise ValidationFailed("Give the target a name, e.g. 'Stolen white Swift'.")
    target = VideoTarget(
        case_id=case_id, kind=kind, title=title[:200], registration=_clean_registration(registration), colour=_clean_colour(colour),
        make_model=(make_model or "").strip()[:120] or None, notes=(notes or "").strip() or None, created_by_id=user.id,
        reference_status="none",
    )
    db.add(target)
    db.flush()
    sha = None
    if photo is not None and filename:
        if not permission_confirmed:
            raise ValidationFailed("Confirm that you are authorised to use this reference photograph.")
        sha = _store_photo(db, target, photo, filename)
    if not target.registration and not target.reference_path:
        raise ValidationFailed("Add a reference photograph, a registration number, or both.")
    audit.record(
        db, action="video.target_created", summary=f"Created {kind} target '{target.title}' for CCTV search", user=user,
        case_id=case_id, entity_type="video_target", entity_id=target.id,
        details={"kind": kind, "registration": target.registration, "colour": target.colour, "make_model": target.make_model,
                 "reference_photo_sha256": sha, "permission_confirmed": bool(sha)},
    )
    try:
        db.commit()
    except Exception:
        db.rollback()
        _remove_files(target)
        raise
    return target


def update_target(db: Session, user: User, target_id: str, data: TargetUpdate) -> VideoTarget:
    target = get_target(db, user, target_id, "analyst")
    changes = {}
    if data.title is not None:
        if not data.title.strip():
            raise ValidationFailed("The name cannot be empty.")
        changes["title"] = data.title.strip()
    if data.registration is not None:
        changes["registration"] = _clean_registration(data.registration)
    if data.colour is not None:
        changes["colour"] = _clean_colour(data.colour)
    if data.make_model is not None:
        changes["make_model"] = data.make_model.strip() or None
    if data.notes is not None:
        changes["notes"] = data.notes.strip() or None
    before = {k: getattr(target, k) for k in changes}
    for k, v in changes.items():
        setattr(target, k, v)
    if target.kind == "vehicle" and not target.registration and not target.reference_path:
        raise ValidationFailed("Keep a reference photograph or a registration number.")
    target.updated_at = utcnow()
    audit.record(db, action="video.target_updated", summary=f"Updated target '{target.title}'", user=user, case_id=target.case_id,
                 entity_type="video_target", entity_id=target.id, details={"from": before, "to": changes})
    db.commit()
    return target


def replace_photo(db: Session, user: User, target_id: str, photo: BinaryIO, filename: str, permission_confirmed: bool) -> VideoTarget:
    target = get_target(db, user, target_id, "analyst")
    if not permission_confirmed:
        raise ValidationFailed("Confirm that you are authorised to use this reference photograph.")
    old = (target.reference_path, target.reference_crop_path)
    sha = _store_photo(db, target, photo, filename)
    target.updated_at = utcnow()
    audit.record(db, action="video.target_photo_replaced", summary=f"Replaced the reference photograph of target '{target.title}'",
                 user=user, case_id=target.case_id, entity_type="video_target", entity_id=target.id,
                 details={"reference_photo_sha256": sha, "permission_confirmed": True})
    db.commit()
    for rel in old:
        if rel:
            storage.delete_file(rel)
    return target


def delete_target(db: Session, user: User, target_id: str) -> None:
    """Deletes the target, its reference photograph and its reviews. The audit log keeps that it existed."""
    target = get_target(db, user, target_id, "analyst")
    files = (target.reference_path, target.reference_crop_path)
    reviews = db.scalar(select(func.count()).select_from(VideoTargetReview).where(VideoTargetReview.target_id == target.id)) or 0
    audit.record(db, action="video.target_deleted", summary=f"Deleted target '{target.title}' and its reference photograph",
                 user=user, case_id=target.case_id, entity_type="video_target", entity_id=target.id,
                 details={"kind": target.kind, "registration": target.registration, "reviews_deleted": reviews,
                          "reference_photo_sha256": target.reference_sha256})
    db.delete(target)
    db.commit()
    for rel in files:
        if rel:
            storage.delete_file(rel)


def target_image(db: Session, user: User, target_id: str, kind: str) -> Path:
    target = get_target(db, user, target_id)
    rel = target.reference_crop_path if kind == "object" else target.reference_path
    if not rel:
        raise NotFoundError("No reference image for this target.")
    return storage.absolute_path(rel)


# ---- comparing -----------------------------------------------------------------------------


def _videos(db: Session, case_id: str, video_ids: list[str] | None) -> list[tuple[EvidenceItem, VideoJob | None]]:
    query = select(EvidenceItem).where(
        EvidenceItem.case_id == case_id, EvidenceItem.category == "video", EvidenceItem.is_current, EvidenceItem.approval_status == "approved"
    )
    if video_ids is not None:
        if not video_ids:
            raise ValidationFailed("Select at least one video.")
        query = query.where(EvidenceItem.id.in_(video_ids))
    items = list(db.scalars(query.order_by(EvidenceItem.created_at)))
    if video_ids is not None and len(items) != len(set(video_ids)):
        raise NotFoundError("One of the selected videos was not found in this case.")
    return [(item, video_svc.latest_analysis(db, item.id)) for item in items]


def _video_ref(db: Session, item: EvidenceItem, job: VideoJob | None) -> VideoRef:
    ref = VideoRef(id=item.id, evidence_code=item.evidence_code, label=item.label, title=item.title, camera_id=item.camera_id,
                   camera_location=item.camera_location, job_id=job.id if job else None, analysed=job is not None,
                   recognition=bool(job and (job.settings or {}).get("recognition")))
    if job:
        ref.vehicles = db.scalar(select(func.count()).select_from(VideoAppearance).where(
            VideoAppearance.job_id == job.id, VideoAppearance.category == "vehicle")) or 0
        ref.plates_read = db.scalar(select(func.count()).select_from(VideoAppearance).where(
            VideoAppearance.job_id == job.id, VideoAppearance.plate_text.is_not(None))) or 0
    return ref


def _review_out(db: Session, r: VideoTargetReview | None) -> TargetReviewOut | None:
    if not r:
        return None
    return TargetReviewOut(status=r.status, note=r.note, reviewed_by_name=video_svc._name(db, r.reviewed_by_id), reviewed_at=r.reviewed_at)  # noqa: SLF001


def _registration_matches(registration: str, appearances: list[VideoAppearance]) -> dict[str, plates.PlateMatch]:
    found: dict[str, plates.PlateMatch] = {}
    for a in appearances:
        if not a.plate_status:
            continue
        m = plates.match(registration, a.plate_text, a.plate_partial, uncertain=a.plate_status == "uncertain")
        if (m is None or m.kind != "exact") and a.plate_masked and 0 < a.plate_masked.count("?") <= 2:
            # Moving vehicle: most characters agreed across frames, one or two did not. Shown as "close", never exact.
            masked = plates.match(registration, a.plate_masked, uncertain=True)
            if masked and masked.kind != "partial" and masked.distance == 0:
                m = plates.PlateMatch("close", a.plate_masked, 0.0,
                                      f"Read across frames as {plates.display(a.plate_masked)}: the readable characters agree; "
                                      f"{a.plate_masked.count('?')} could not be read consistently.")
        if m is None and a.plate_alternatives:  # a less supported reading of the same plate
            for alt in a.plate_alternatives:
                alt_match = plates.match(registration, alt, uncertain=True)
                if alt_match and alt_match.kind != "partial":
                    m = plates.PlateMatch("close", alt, alt_match.distance,
                                          f"Most often read as {plates.display(a.plate_text or '')}, but some frames read {plates.display(alt)}.")
                    break
        if m:
            found[a.id] = m
    order = {"exact": 0, "close": 1, "partial": 2}
    return dict(sorted(found.items(), key=lambda kv: (order[kv[1].kind], kv[1].distance)))


def _similarities(db: Session, target: VideoTarget, job_ids: list[str]) -> dict[str, float]:
    """Highest cosine similarity between the reference and any fingerprint of each appearance."""
    if target.reference_status != "ready" or not target.reference_vector or not job_ids:
        return {}
    ref = np.frombuffer(target.reference_vector, dtype=np.float32)
    rows = db.execute(
        select(VideoEmbedding.appearance_id, VideoEmbedding.vector)
        .where(VideoEmbedding.job_id.in_(job_ids), VideoEmbedding.model == target.reference_model)
    ).all()
    if not rows:
        return {}
    ids = [r[0] for r in rows]
    matrix = np.frombuffer(b"".join(r[1] for r in rows), dtype=np.float32).reshape(len(rows), -1)
    if matrix.shape[1] != ref.shape[0]:
        return {}
    scores = matrix @ ref
    best: dict[str, float] = {}
    for appearance_id, score in zip(ids, scores.tolist(), strict=True):
        if score > best.get(appearance_id, -2.0):
            best[appearance_id] = score
    return best


def match_label(kind: str | None, evidence: str | None, status: str | None) -> str | None:
    """One label for a registration match, from how well it matched and how strong the plate evidence was.

    A rule, not a probability: "High-confidence candidate" needs an exact match of a plate whose every
    character agreed across at least three frames. It still needs an investigator to confirm it.
    """
    if kind is None:
        return None
    if evidence is None:  # analysed before multi-frame evidence existed
        evidence = "possible" if status == "read" else "uncertain"
    if kind == "exact" and evidence == "high":
        return plates.EVIDENCE_LABELS["high"]
    if kind in ("exact", "close") and evidence in ("high", "possible"):
        return plates.EVIDENCE_LABELS["possible"]
    return plates.EVIDENCE_LABELS["uncertain"]


def _match(db: Session, a: VideoAppearance, items: dict[str, tuple[EvidenceItem, VideoRef]], reviews: dict[str, VideoTargetReview],
           colour: str | None, plate: plates.PlateMatch | None = None, similarity: float | None = None) -> TargetMatch:
    item, ref = items[a.evidence_item_id]
    m = TargetMatch(appearance=video_svc._appearance_out(db, a, item), video=ref, review=_review_out(db, reviews.get(a.id)))  # noqa: SLF001
    if plate:
        m.plate_match, m.plate_detail, m.plate_distance = plate.kind, plate.detail, plate.distance
        m.match_label = match_label(plate.kind, a.plate_evidence, a.plate_status)
    if similarity is not None:
        m.similarity, m.similarity_band = round(similarity, 4), _band(similarity)
    if colour and a.colour:
        m.colour_agrees = a.colour == colour
    return m


def search(db: Session, user: User, target_id: str, data: TargetSearchRequest) -> TargetResults:
    target = get_target(db, user, target_id)
    if target.reference_status == "pending":
        raise ValidationFailed("The reference photograph is still being analysed by the video worker. Try again in a moment.")
    videos = _videos(db, target.case_id, data.video_ids)
    refs = {item.id: (item, _video_ref(db, item, job)) for item, job in videos}
    jobs = [job for _, job in videos if job]
    appearances = list(db.scalars(
        select(VideoAppearance).where(VideoAppearance.job_id.in_([j.id for j in jobs]), VideoAppearance.category == target.kind)
    )) if jobs else []
    by_id = {a.id: a for a in appearances}
    reviews = {r.appearance_id: r for r in db.scalars(select(VideoTargetReview).where(VideoTargetReview.target_id == target.id))}
    colour = target.colour or target.reference_colour

    plate_found = _registration_matches(target.registration, appearances) if target.registration else {}
    sims = _similarities(db, target, [j.id for j in jobs])
    ranked = sorted((aid for aid in sims if aid in by_id), key=lambda aid: -sims[aid])[: data.visual_limit]

    registration_matches = [_match(db, by_id[aid], refs, reviews, colour, plate=m, similarity=sims.get(aid)) for aid, m in plate_found.items()]
    visual_matches = [_match(db, by_id[aid], refs, reviews, colour, plate=plate_found.get(aid), similarity=sims[aid]) for aid in ranked]
    confirmed_ids = [aid for aid, r in reviews.items() if r.status == "confirmed" and aid in by_id]
    confirmed = sorted(
        (_match(db, by_id[aid], refs, reviews, colour, plate=plate_found.get(aid), similarity=sims.get(aid)) for aid in confirmed_ids),
        key=lambda m: (m.video.evidence_code, m.appearance.start_seconds),
    )

    notes = []
    not_analysed = [r for _, r in refs.values() if not r.analysed]
    without = [r for _, r in refs.values() if r.analysed and not r.recognition]
    if not_analysed:
        notes.append(f"{len(not_analysed)} selected video(s) have not been analysed yet and were not searched: "
                     + ", ".join(r.label for r in not_analysed) + ".")
    if without:
        notes.append(f"{len(without)} video(s) were analysed before number plates and appearance fingerprints were added. "
                     "Analyse them again to include them: " + ", ".join(r.label for r in without) + ".")
    if target.registration and not any(r.plates_read for _, r in refs.values()):
        notes.append("No number plate could be read in the searched videos (plates too small, blurred or at an angle), "
                     "so the registration could not be compared. Use the appearance results.")
    if target.reference_status == "failed":
        notes.append(f"The reference photograph could not be analysed: {target.reference_error}")
    if target.reference_status == "none":
        notes.append("No reference photograph: only the registration number was compared.")

    audit.record(
        db, action="video.target_searched", summary=f"Searched CCTV for target '{target.title}'", user=user, case_id=target.case_id,
        entity_type="video_target", entity_id=target.id,
        details={"videos": [r.evidence_code for _, r in refs.values()], "registration": target.registration,
                 "exact": sum(1 for m in plate_found.values() if m.kind == "exact"),
                 "close": sum(1 for m in plate_found.values() if m.kind == "close"),
                 "partial": sum(1 for m in plate_found.values() if m.kind == "partial"),
                 "visual_results": len(visual_matches), "top_similarity": round(sims[ranked[0]], 4) if ranked else None},
    )
    db.commit()
    return TargetResults(
        target=target_out(db, target), videos=[r for _, r in refs.values()], registration_searched=target.registration,
        registration_matches=registration_matches, visual_matches=visual_matches, confirmed=confirmed,
        vehicles_compared=len(appearances), notes=notes,
    )


def plate_search(db: Session, user: User, case_id: str, data: PlateSearchRequest) -> PlateSearchResults:
    """Registration-number search across a case's analysed videos, without creating a target."""
    access.require(db, user, case_id)
    registration = _clean_registration(data.registration)
    videos = _videos(db, case_id, data.video_ids)
    refs = {item.id: (item, _video_ref(db, item, job)) for item, job in videos}
    jobs = [job.id for _, job in videos if job]
    appearances = list(db.scalars(
        select(VideoAppearance).where(VideoAppearance.job_id.in_(jobs), VideoAppearance.category == "vehicle")
    )) if jobs else []
    found = _registration_matches(registration, appearances)
    by_id = {a.id: a for a in appearances}
    matches = [_match(db, by_id[aid], refs, {}, None, plate=m) for aid, m in found.items()]
    audit.record(db, action="video.plate_searched", summary=f"Searched CCTV for registration {plates.display(registration)}", user=user,
                 case_id=case_id, entity_type="case", entity_id=case_id,
                 details={"registration": registration, "videos": [r.evidence_code for _, r in refs.values()],
                          "exact": sum(1 for m in found.values() if m.kind == "exact"), "results": len(found)})
    db.commit()
    return PlateSearchResults(registration_searched=registration, videos=[r for _, r in refs.values()], matches=matches,
                              vehicles_compared=len(appearances), plates_read=sum(1 for a in appearances if a.plate_text),
                              insufficient_evidence=sum(1 for a in appearances if a.plate_status is not None and not a.plate_text))


REVIEW_WORDS = {"confirmed": "confirmed as", "rejected": "rejected as not", "needs_review": "marked for further review as possibly",
                "unreviewed": "returned to unreviewed for"}


def review(db: Session, user: User, target_id: str, data: TargetReviewRequest) -> TargetReviewOut | None:
    target = get_target(db, user, target_id, "analyst")
    a = db.get(VideoAppearance, data.appearance_id)
    if not a or a.case_id != target.case_id:
        raise NotFoundError(video_svc.APPEARANCE_NOT_FOUND)
    row = db.scalar(select(VideoTargetReview).where(VideoTargetReview.target_id == target.id, VideoTargetReview.appearance_id == a.id))
    previous = row.status if row else "unreviewed"
    if data.status == "unreviewed":
        if row:
            db.delete(row)
        row = None
    else:
        if not row:
            row = VideoTargetReview(target_id=target.id, appearance_id=a.id, status=data.status, reviewed_at=utcnow())
            db.add(row)
        row.status, row.note, row.reviewed_by_id, row.reviewed_at = data.status, data.note.strip() or None, user.id, utcnow()
    item = db.get(EvidenceItem, a.evidence_item_id)
    audit.record(
        db, action="video.target_match_reviewed",
        summary=f"Appearance {a.number} ({a.label}, {video_svc._clock(a.start_seconds)}) in {item.label} {REVIEW_WORDS[data.status]} target '{target.title}'",  # noqa: SLF001
        user=user, case_id=target.case_id, entity_type="video_target", entity_id=target.id,
        details={"appearance_id": a.id, "evidence_code": item.evidence_code, "number": a.number, "track_id": a.track_id,
                 "start_seconds": a.start_seconds, "plate_text": a.plate_text, "from": previous, "to": data.status, "note": data.note.strip()},
    )
    db.commit()
    return _review_out(db, row)
