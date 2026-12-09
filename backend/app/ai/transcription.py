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


@dataclass
class TranscriptionResult:
    text: str
    language: str | None
    segments: list[dict[str, Any]] = field(default_factory=list)
    provider: str = ""


def transcribe(path: Path, language: str | None = None) -> TranscriptionResult:
    settings = get_settings()
    if not settings.stt_configured:
        raise ServiceUnavailable("No speech-to-text provider is configured (set STT_PROVIDER and OPENAI_API_KEY).")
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
        raise ServiceUnavailable(f"Transcription API error {exc.response.status_code}: {exc.response.text[:300]}") from exc
    except httpx.HTTPError as exc:
        raise ServiceUnavailable(f"Transcription request failed: {exc}") from exc
    segments = [
        {"start": s.get("start"), "end": s.get("end"), "text": (s.get("text") or "").strip()}
        for s in body.get("segments") or []
    ]
    return TranscriptionResult(
        text=(body.get("text") or "").strip(),
        language=body.get("language"),
        segments=segments,
        provider=f"openai:{model}",
    )
