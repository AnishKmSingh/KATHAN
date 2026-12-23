"""Person profile photographs.

A photograph is optional. The upload is checked (type, size, that it really is
an image), then stored as a cleaned JPEG copy:

- turned upright using the camera's orientation tag, then all metadata (EXIF,
  GPS location, camera details) is dropped;
- scaled down to at most 1024 px on its longest side, never stretched;
- transparent areas are placed on white.

The upload itself is not kept. A profile photograph is a reference picture for
the investigator, not evidence; evidence belongs in the Evidence Vault, where
originals are preserved unchanged.

Photographs are stored under the case's folder and only served through
GET /api/persons/{id}/photo, which checks the investigator's case role.
"""

import io
import logging
import uuid
from typing import BinaryIO

from PIL import Image, ImageOps, UnidentifiedImageError

from app.core.config import get_settings
from app.core.errors import ValidationFailed
from app.db.base import utcnow
from app.models import Person, User
from app.services import audit, storage, video_faces

log = logging.getLogger(__name__)

ALLOWED_EXTENSIONS = {"jpg", "jpeg", "png", "webp"}
ALLOWED_FORMATS = {"JPEG", "PNG", "WEBP"}  # what Pillow must recognise in the file itself
MAX_SIDE = 1024
MAX_PIXELS = 50_000_000  # refuse absurd dimensions before decoding (memory safety)


def _read_limited(stream: BinaryIO, max_bytes: int) -> bytes:
    data = stream.read(max_bytes + 1)
    if len(data) > max_bytes:
        raise ValidationFailed(f"The photograph is larger than the {max_bytes // (1024 * 1024)} MB limit.")
    if not data:
        raise ValidationFailed("The uploaded file is empty.")
    return data


def clean_photo(data: bytes) -> bytes:
    """Validate an uploaded image and return a cleaned, metadata-free JPEG."""
    try:
        with Image.open(io.BytesIO(data)) as probe:
            fmt = probe.format
            width, height = probe.size
            if fmt not in ALLOWED_FORMATS:
                raise ValidationFailed("This file is not a JPG, PNG or WEBP image.")
            if width * height > MAX_PIXELS:
                raise ValidationFailed("The photograph's dimensions are too large.")
            probe.verify()  # detects truncated or corrupt files
        with Image.open(io.BytesIO(data)) as img:
            img.seek(0)  # animated images: first frame only
            img = ImageOps.exif_transpose(img)
            if img.mode in ("RGBA", "LA", "P"):
                img = img.convert("RGBA")
                background = Image.new("RGB", img.size, "white")
                background.paste(img, mask=img.getchannel("A"))
                img = background
            else:
                img = img.convert("RGB")
            img.thumbnail((MAX_SIDE, MAX_SIDE), Image.Resampling.LANCZOS)  # keeps the aspect ratio
            out = io.BytesIO()
            img.save(out, format="JPEG", quality=88, optimize=True)  # no exif= → no metadata
            return out.getvalue()
    except ValidationFailed:
        raise
    except (UnidentifiedImageError, OSError, SyntaxError, ValueError, Image.DecompressionBombError) as exc:
        raise ValidationFailed("This file could not be read as an image. Use a JPG, PNG or WEBP photograph.") from exc


def _remove_file(relative_path: str | None) -> None:
    if relative_path and not storage.delete_file(relative_path):
        log.warning("Could not remove old profile photograph %s", relative_path)


def set_photo(db, person: Person, user: User, stream: BinaryIO, filename: str, permission_confirmed: bool) -> Person:  # noqa: ANN001
    if not permission_confirmed:
        raise ValidationFailed("Confirm that you have permission to use this photograph.")
    ext = storage.file_extension(filename)
    if ext not in ALLOWED_EXTENSIONS:
        raise ValidationFailed(f"File type '.{ext or '?'}' is not supported. Use JPG, JPEG, PNG or WEBP.")
    cleaned = clean_photo(_read_limited(stream, get_settings().max_photo_mb * 1024 * 1024))

    relative = f"cases/{person.case_id}/photos/{person.id}_{uuid.uuid4().hex}.jpg"
    _, sha = storage.save_bytes(cleaned, relative)
    old = person.photo_path
    person.photo_path = relative
    person.photo_sha256 = sha
    person.photo_updated_at = utcnow()
    person.photo_uploaded_by_id = user.id
    audit.record(
        db,
        action="person.photo_replaced" if old else "person.photo_added",
        summary=f"{'Replaced' if old else 'Added'} the photograph of {person.name}",
        user=user,
        case_id=person.case_id,
        entity_type="person",
        entity_id=person.id,
        details={"sha256": sha, "permission_confirmed": True, "original_filename": storage.safe_filename(filename)},
    )
    try:
        old_face = video_faces.photo_changed(db, person)  # the worker makes a new face reference for Find in CCTV
        db.commit()
    except Exception:
        db.rollback()
        _remove_file(relative)
        raise
    _remove_file(old)
    _remove_file(old_face)
    db.refresh(person)
    return person


def remove_photo(db, person: Person, user: User) -> Person:  # noqa: ANN001
    old = person.photo_path
    if not old:
        return person
    person.photo_path = None
    person.photo_sha256 = None
    person.photo_updated_at = None
    person.photo_uploaded_by_id = None
    audit.record(
        db,
        action="person.photo_removed",
        summary=f"Removed the photograph of {person.name}",
        user=user,
        case_id=person.case_id,
        entity_type="person",
        entity_id=person.id,
    )
    old_face = video_faces.photo_removed(db, person)
    db.commit()
    _remove_file(old)
    _remove_file(old_face)
    db.refresh(person)
    return person


def portrait(person: Person, width_px: int, height_px: int) -> bytes | None:
    """A centre-cropped copy at a fixed aspect ratio (for reports), or None if there is no readable photograph."""
    if not person.photo_path:
        return None
    try:
        with Image.open(storage.absolute_path(person.photo_path)) as img:
            fitted = ImageOps.fit(img.convert("RGB"), (width_px, height_px), Image.Resampling.LANCZOS, centering=(0.5, 0.35))
            out = io.BytesIO()
            fitted.save(out, format="JPEG", quality=90)
            return out.getvalue()
    except Exception:  # noqa: BLE001 — a missing photo must never stop a report
        log.warning("Profile photograph of person %s could not be read", person.id)
        return None
