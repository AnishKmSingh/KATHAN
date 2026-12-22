"""Queue local analysis only for approved current evidence and a same-case reference."""
import hashlib
import json
import time
import uuid

from pydantic import BaseModel

from app.core.config import get_settings
from app.core.errors import ConflictError, NotFoundError, ServiceUnavailable, ValidationFailed
from app.models import Person
from app.services import audit, evidence


class Request(BaseModel):
    person_id: str | None = None
    poll: bool = False
    authorised: bool = False


def review(db, user, item, request: Request):
    if not item.is_current or item.approval_status != "approved":
        raise ConflictError("Owner approval is required first.")
    if item.file_type not in evidence.VIDEO_EXT:
        raise ValidationFailed("Select an MP4 recording.")
    person = None
    if request.person_id:
        if not request.authorised:
            raise ValidationFailed("Confirm permission to compare this photograph.")
        person = db.get(Person, request.person_id)
        if not person or person.case_id != item.case_id or not person.photo_path:
            raise NotFoundError("Reference photograph unavailable.")
    job = dict(case=item.case_id, video=item.stored_path, video_hash=item.sha256,
               photo=person.photo_path if person else None, photo_hash=person.photo_sha256 if person else None)
    key = hashlib.sha256(json.dumps([user.id,item.id,job]).encode()).hexdigest()
    folder = get_settings().storage_dir / "video-review"
    result = folder / (key + ".json")
    queued = folder / (key + ".job")
    data = {"progress": 0}
    if result.exists() and time.time()-result.stat().st_mtime < 900:
        data = json.loads(result.read_text(encoding="utf8"))
        if "error" in data:
            result.unlink(missing_ok=True)
            raise ServiceUnavailable(data["error"])
        if data["progress"] == 100:
            return data
    ready = folder / "ready"
    if not ready.exists() or time.time()-ready.stat().st_mtime > 45:
        raise ServiceUnavailable("Start the local video worker with python vision/worker.py from KATHAN.")
    if queued.exists():
        return data
    if request.poll:
        raise ConflictError("Result expired or the reference changed. Start another review.")
    audit.record(db, user=user, case_id=item.case_id, entity_id=item.id, entity_type="evidence",
                 action="evidence.local_review", summary="Requested local anomaly review",
                 details={"sha256":item.sha256,"reference":request.person_id,"photo_sha256":job["photo_hash"]})
    db.commit()
    temp = folder / (uuid.uuid4().hex + ".new")
    temp.write_text(json.dumps(job), encoding="utf8")
    temp.replace(queued)
    return {"progress":0}
