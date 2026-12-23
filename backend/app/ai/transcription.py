"""Speech-to-text for audio/video statements (OpenAI transcription API when configured).

If no provider is configured the statement is marked `unavailable` and the
investigator enters the transcript manually. A transcript is never faked.
"""

from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

import httpx

from app.core.config import get_settings
from app.core.errors import ServiceUnavailable


# Formats the OpenAI transcription API accepts. KATHAN stores others too, but cannot send them.
OPENAI_FORMATS = {"flac", "mp3", "mp4", "mpeg", "mpga", "m4a", "ogg", "wav", "webm"}
# whisper-1 answers with the language's English name.
_LANGUAGE_CODES = {"english": "en", "hindi": "hi"}
_API_ERRORS = {
    401: "OpenAI did not accept the API key. Check OPENAI_API_KEY.",
    413: "The recording is too large for the speech-to-text service (limit 25 MB).",
    429: "The OpenAI account is out of credit or over its rate limit. Check billing, then try again.",
}


@dataclass
class TranscriptionResult:
    text: str
    language: str | None
    segments: list[dict[str, Any]] = field(default_factory=list)
    provider: str = ""
    language_probability: float | None = None


def transcribe(path: Path, language: str | None = None) -> TranscriptionResult:
    settings = get_settings()
    if not settings.openai_stt_configured:
        raise ServiceUnavailable("No speech-to-text provider is configured (set STT_PROVIDER and OPENAI_API_KEY).")
    ext = path.suffix.lower().lstrip(".")
    if ext not in OPENAI_FORMATS:
        raise ServiceUnavailable(
            f"The speech-to-text service cannot read .{ext} files. Upload the recording as MP3, WAV, M4A or MP4, or type the transcript."
        )
    model = settings.openai_stt_model
    data: dict[str, str] = {"model": model, "response_format": "verbose_json"}
    if model == "whisper-1":
        data["timestamp_granularities[]"] = "segment"
    if language in {"en", "hi"}:
        data["language"] = language
    try:
        with path.open("rb") as fh:
            response = httpx.post(
                "https://api.openai.com/v1/audio/transcriptions",
                headers={"Authorization": f"Bearer {settings.openai_api_key.get_secret_value()}"},
                data=data,
                files={"file": (path.name.split("_", 1)[-1], fh)},
                timeout=300,
            )
        response.raise_for_status()
        body = response.json()
    except httpx.HTTPStatusError as exc:
        code = exc.response.status_code
        # The raw response is not shown: it can contain part of the API key.
        raise ServiceUnavailable(_API_ERRORS.get(code, f"The speech-to-text service could not process this recording (HTTP {code}).")) from exc
    except httpx.HTTPError as exc:
        raise ServiceUnavailable(f"The speech-to-text service could not be reached ({type(exc).__name__}). Try again shortly.") from exc
    text = (body.get("text") or "").strip()
    if not text:
        raise ServiceUnavailable("No speech was found in this recording.")
    spoken = (body.get("language") or "").lower()
    segments = [
        {"start": s.get("start"), "end": s.get("end"), "text": (s.get("text") or "").strip()}
        for s in body.get("segments") or []
    ]
    return TranscriptionResult(
        text=text,
        language=_LANGUAGE_CODES.get(spoken, spoken)[:20] or None,
        segments=segments,
        provider=f"openai:{model}",
    )
