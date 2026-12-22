"""Read-only, source-linked media comparisons. Model suggestions never become case findings."""
import base64
import hashlib
import re
import subprocess
from pathlib import Path
from tempfile import TemporaryDirectory
from typing import Literal

from pydantic import BaseModel, Field, ValidationError
from sqlalchemy.orm import Session

from app.ai import groq_review
from app.core.config import get_settings
from app.core.errors import ConflictError, NotFoundError, ServiceUnavailable, ValidationFailed
from app.models import EvidenceItem, Statement, User
from app.services import audit, evidence, storage

INSTRUCTIONS = """Compare only explicit words in the statement with observable details in the supplied samples.
Return JSON {"observations":[{"kind":"frame" or "speech","index":0,"quote":"exact substring of statement",
"observation":"literal visible detail or exact transcript quote","assessment":"consistent" or "possible discrepancy"
or "unclear","reason":"what differs or agrees and what remains unknown","circle":null}]}.
Index is zero based within the corresponding frames or speech list. Frame images follow the listed order.
For a localized visual detail, circle can be {"x":0.5,"y":0.5,"radius":0.1} in fractions from the top left,
radius relative to shorter side. Mark objects or clothing only, never a face. No circle for speech.
Do not identify people, infer who is speaking or match faces. Compare descriptions of objects, actions, clothing
and setting only. Never label a suspect, guilt, deception or truth. An absence in samples is inconclusive.
File offsets are not wall clock times. If there is no grounded comparison return an empty observations list.
Limit to 8 observations."""


class ReviewRequest(BaseModel):
    statement_id: str
    start: int = Field(default=0, ge=0, le=86400)
    seconds: int = Field(default=30, ge=3, le=120)
    consent: bool = False


class Circle(BaseModel):
    x: float = Field(ge=0, le=1)
    y: float = Field(ge=0, le=1)
    radius: float = Field(gt=0, le=0.5)


class Observation(BaseModel):
    kind: Literal["frame", "speech"]
    index: int = Field(ge=0)
    quote: str = Field(min_length=1, max_length=2000)
    observation: str = Field(min_length=1, max_length=1500)
    assessment: Literal["consistent", "possible discrepancy", "unclear"]
    reason: str = Field(min_length=1, max_length=1500)
    circle: Circle | None = None


def sample(path: Path, video: bool, data: ReviewRequest):
    from imageio_ffmpeg import get_ffmpeg_exe

    base = [get_ffmpeg_exe(), "-nostdin", "-hide_banner", "-protocol_whitelist", "file",
            "-threads", "2", "-ss", str(data.start), "-t", str(data.seconds),
            "-f", "mov" if video else "mp3", "-i", str(path)]
    frames = []
    with TemporaryDirectory() as folder:
        if video:
            # Preserve the actual presentation timestamps instead of assuming constant frame rate.
            vf = (f"select=isnan(prev_selected_t)+gte(t-prev_selected_t\\,{data.seconds / 3}),"
                  "scale=960:720:force_original_aspect_ratio=decrease,showinfo")
            proc = subprocess.run(base + ["-an", "-vf", vf, "-fps_mode", "vfr", "-frames:v", "3",
                                          "-q:v", "3", folder + "/frame%d.jpg"],
                                  capture_output=True, timeout=35)
            times = re.findall(rb"\bn:\s*\d+\s+pts:\s*-?\d+\s+pts_time:([\d.e+-]+)", proc.stderr)
            for ts, image in zip(times, sorted(Path(folder).glob("frame*.jpg"))):
                frames.append({"at": round(data.start + float(ts), 3),
                               "image": base64.b64encode(image.read_bytes()).decode()})
            if proc.returncode or not frames:
                raise ValidationFailed("No readable video frames here. Check the file or choose an earlier start.")
        audio = subprocess.run(base + ["-vn", "-ac", "1", "-ar", "16000", "-f", "wav", "pipe:1"],
                               capture_output=True, timeout=35)
        if audio.returncode or len(audio.stdout) < 100:
            if video:
                return frames, []
            raise ValidationFailed("No readable audio in this interval.")
        speech = []
        for row in groq_review.transcribe(audio.stdout):
            if not (0 <= row["start"] <= row["end"] <= data.seconds + 1):
                continue
            speech.append({"at": data.start + row["start"], "end": data.start + row["end"], "text": row["text"].strip()})
        return frames, speech


def compare(db: Session, item: EvidenceItem, user: User, data: ReviewRequest):
    if not item.is_current or item.approval_status != "approved":
        raise ConflictError("Owner approval is required before AI review.")
    if item.file_type not in evidence.AUDIO_EXT | evidence.VIDEO_EXT or not data.consent:
        raise ValidationFailed("Choose audio or video and authorise the external review.")
    st = db.get(Statement, data.statement_id)
    if not st or st.case_id != item.case_id:
        raise NotFoundError("Statement not found.")
    if not st.text.strip() or len(st.text) > 30000:
        raise ValidationFailed("Choose a statement with 1 to 30,000 characters of text.")
    path = storage.absolute_path(item.stored_path)
    try:
        with path.open("rb") as stream:
            if hashlib.file_digest(stream, "sha256").hexdigest() != item.sha256:
                raise ConflictError("The original file hash changed. Verify integrity before continuing.")
        frames, speech = sample(path, item.file_type in evidence.VIDEO_EXT, data)
    except (OSError, subprocess.TimeoutExpired, ImportError):
        raise ServiceUnavailable("Cannot read media. Check FFmpeg installation or try a shorter interval.") from None
    if not frames and not speech:
        raise ValidationFailed("No speech was transcribed. Try a different interval.")
    result = groq_review.ask(INSTRUCTIONS, {"statement": st.text, "speech": speech,
                             "frames": [f["at"] for f in frames]}, [f["image"] for f in frames])
    valid = []
    if not isinstance(result.get("observations"), list):
        raise ServiceUnavailable("Invalid review response. Try a shorter interval.")
    for row in result["observations"][:8]:
        try:
            obs = Observation.model_validate(row)
        except ValidationError:
            continue
        samples = frames if obs.kind == "frame" else speech
        if obs.index >= len(samples) or obs.quote not in st.text:
            continue
        if obs.kind == "speech":
            obs.circle = None
            if obs.observation not in samples[obs.index]["text"]:
                continue
        valid.append(obs.model_dump())
    details = {"statement_id": st.id, "statement_sha256": hashlib.sha256(st.text.encode()).hexdigest(),
               "sha256": item.sha256, "start": data.start, "seconds": data.seconds,
               "model": get_settings().groq_review_model, "samples": [f["at"] for f in frames]}
    audit.record(db, user=user, case_id=item.case_id, entity_id=item.id, entity_type="evidence",
                 action="evidence.media_review", summary=f"Requested AI comparison of {item.label} for human review",
                 details=details)
    db.commit()
    return {**details, "frames": frames, "speech": speech, "observations": valid}
