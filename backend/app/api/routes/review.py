from hashlib import sha256

from fastapi import APIRouter, File, Form, UploadFile
from pydantic import ValidationError

from app.api.deps import CurrentUser, DB, EditorCase
from app.core.errors import ForbiddenError, ValidationFailed
from app.schemas.cases import CaseCreate
from app.services import cases
from app.services import document_import, evidence, media_review, video_review

router = APIRouter(tags=["assisted review"])


@router.post("/cases/{case_id}/document-import")
def import_document(case: EditorCase, user: CurrentUser, db: DB, file: UploadFile = File(...),
                    consent: bool = Form(False), manual: bool = Form(False), draft: str | None = Form(None), digest: str = Form("")) -> dict:
    return _import(case, user, db, file, consent, manual, draft, digest)


@router.post("/cases/document-import")
def create_from_document(user: CurrentUser, db: DB, file: UploadFile = File(...),
                         consent: bool = Form(False), manual: bool = Form(False),
                         draft: str | None = Form(None), digest: str = Form("")) -> dict:
    if user.posting_status not in ("legacy", "verified"):
        raise ForbiddenError("Verify your department before creating a case.")
    return _import(None, user, db, file, consent, manual, draft, digest)


def _import(case, user, db, file, consent, manual, draft, digest):
    filename = file.filename or ""
    raw = file.file.read(8 * 1024 * 1024 + 1)
    text = document_import.source(raw, filename)
    fingerprint = sha256(raw).hexdigest()
    if draft is None:
        if manual:
            if case:
                blank = document_import.Draft(date=str(case.incident_date or ""), location=case.location or "",
                                              description=case.description or "")
            else:
                try:
                    blank = document_import.local_draft(text)
                except ValidationError:
                    blank = document_import.Draft()
            return {"draft": blank.model_dump(), "digest": fingerprint, "source": text}
        if not consent:
            raise ValidationFailed("Authorise external extraction before sending the document text.")
        return {**document_import.preview(case, text), "digest": fingerprint}
    if digest != fingerprint or len(draft) > 250000:
        raise ValidationFailed("Document changed or draft too large. Preview it again.")
    try:
        reviewed = document_import.Draft.model_validate_json(draft)
        if case is None:
            if not reviewed.timezone or not reviewed.description:
                raise ValidationFailed("Enter a case timezone and description.")
            try:
                data = CaseCreate(case_number=reviewed.case_number, title=reviewed.title, category=reviewed.category,
                                  timezone=reviewed.timezone, incident_date=reviewed.date,
                                  location=reviewed.location, description=reviewed.description)
            except ValidationError:
                raise ValidationFailed("Check case ID, title, category and incident date.") from None
            case = cases.create_case(db, data, user, commit=False)
        return {"case_id": case.id, **document_import.apply(db, case, user, reviewed, raw, filename)}
    except (ValueError, ValidationError):
        raise ValidationFailed("Check missing fields, roles, dates, claim types and 24-hour times.") from None


@router.post("/evidence/{item_id}/anomaly-review")
def review_anomaly(item_id: str, data: video_review.Request, user: CurrentUser, db: DB) -> dict:
    item = evidence.get_item(db, item_id, user, "analyst")
    return video_review.review(db, user, item, data)


@router.post("/evidence/{item_id}/media-review")
def review_media(item_id: str, data: media_review.ReviewRequest, user: CurrentUser, db: DB) -> dict:
    item = evidence.get_item(db, item_id, user, "analyst")
    return media_review.compare(db, item, user, data)
