"""Sarvam AI: speech-to-text in Indian languages and text translation into English.

Endpoints follow Sarvam's API documentation (docs.sarvam.ai, checked 23 Dec 2026):

* POST /speech-to-text            recordings of at most 30 seconds (longer ones are refused with HTTP 400)
* POST /speech-to-text/job/v1 ... the Batch API for longer recordings (up to 2 hours per file)
* POST /translate                 text translation (sarvam-translate:v1: up to 2000 characters per request)
* POST /text-lid                  language identification of text (11 languages)

The API key is sent only in the `api-subscription-key` header and never appears in errors or logs.
Error messages from Sarvam are not passed on verbatim: only the HTTP status and Sarvam's error code.
Nothing here invents a transcript or a translation: an empty or failed answer is an error.
"""

import json
import logging
import re
import time
import wave
from collections.abc import Callable
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

import httpx

from app.ai.transcription import TranscriptionResult
from app.core.config import get_settings
from app.core.errors import ServiceUnavailable

log = logging.getLogger(__name__)

BASE_URL = "https://api.sarvam.ai"

# Languages Sarvam's speech-to-text (saaras) and sarvam-translate:v1 accept, by BCP-47 code.
LANGUAGES: dict[str, str] = {
    "en-IN": "English",
    "hi-IN": "Hindi",
    "bn-IN": "Bengali",
    "ta-IN": "Tamil",
    "te-IN": "Telugu",
    "ml-IN": "Malayalam",
    "kn-IN": "Kannada",
    "mr-IN": "Marathi",
    "gu-IN": "Gujarati",
    "pa-IN": "Punjabi",
    "od-IN": "Odia",
    "as-IN": "Assamese",
    "ur-IN": "Urdu",
    "ne-IN": "Nepali",
    "kok-IN": "Konkani",
    "ks-IN": "Kashmiri",
    "sd-IN": "Sindhi",
    "sa-IN": "Sanskrit",
    "sat-IN": "Santali",
    "mni-IN": "Manipuri",
    "brx-IN": "Bodo",
    "mai-IN": "Maithili",
    "doi-IN": "Dogri",
}
ENGLISH = "en-IN"
# Older KATHAN statements store short codes.
_LEGACY = {"en": "en-IN", "hi": "hi-IN"}

# Recording formats the speech-to-text API lists (WAV, MP3, AAC, AIFF, OGG, OPUS, FLAC, MP4/M4A, AMR, WMA, WebM).
STT_FORMATS = {"wav", "mp3", "mpga", "mpeg", "aac", "aiff", "aif", "ogg", "opus", "flac", "mp4", "m4a", "amr", "wma", "webm"}
REST_MAX_SECONDS = 30.0
TRANSLATE_LIMITS = {"mayura:v1": 1000, "sarvam-translate:v1": 2000}
LID_MAX_CHARS = 1000

_HTTP_ERRORS = {
    400: "Sarvam could not accept this request",
    402: "The Sarvam account has no credit left. Top it up, then try again.",
    403: "Sarvam did not accept the API key. Check SARVAM_API_KEY in the backend .env file.",
    413: "The file is too large for Sarvam",
    422: "Sarvam could not process this input",
    429: "Sarvam's rate limit was reached. Wait a minute, then try again.",
}


def normalise_language(code: str | None) -> str | None:
    """'ml-IN', 'ml-in' or the legacy 'hi' -> the code Sarvam uses; None for empty / auto / unknown."""
    if not code:
        return None
    text = code.strip()
    if text.lower() in {"", "auto", "unknown"}:
        return None
    if text.lower() in _LEGACY:
        return _LEGACY[text.lower()]
    for known in LANGUAGES:
        if known.lower() == text.lower():
            return known
    return text


def language_name(code: str | None) -> str | None:
    norm = normalise_language(code)
    return LANGUAGES.get(norm or "", norm)


def is_english(code: str | None) -> bool:
    return normalise_language(code) == ENGLISH


class SarvamError(ServiceUnavailable):
    """A Sarvam request failed. `retryable` says whether trying again later can help."""

    def __init__(self, message: str, *, status: int | None = None, code: str | None = None, retryable: bool = False) -> None:
        super().__init__(message)
        self.status = status
        self.code = code
        self.retryable = retryable


class RecordingTooLong(SarvamError):
    """The synchronous endpoint refused the recording because it is longer than 30 seconds."""


def _key() -> str:
    settings = get_settings()
    key = settings.sarvam_api_key.get_secret_value().strip()
    if not key:
        raise SarvamError("Sarvam is not configured: set SARVAM_API_KEY in the backend .env file.")
    return key


def _headers() -> dict[str, str]:
    return {"api-subscription-key": _key()}


def _error_code(response: httpx.Response) -> tuple[str | None, str]:
    try:
        err = response.json().get("error") or {}
        return (str(err.get("code")) if err.get("code") else None), str(err.get("message") or "")
    except (ValueError, AttributeError):
        return None, ""


def _raise_for(response: httpx.Response, what: str) -> None:
    if response.is_success:
        return
    status = response.status_code
    code, message = _error_code(response)
    if status == 400 and "duration" in message.lower():
        raise RecordingTooLong("The recording is longer than 30 seconds.", status=status, code=code)
    base = _HTTP_ERRORS.get(status, f"Sarvam {what} failed")
    detail = f" (HTTP {status}{', ' + code if code else ''})"
    raise SarvamError(base.rstrip(".") + detail + ("" if base.endswith(".") else "."), status=status, code=code, retryable=status in {429, 500, 502, 503, 504})


def _request(method: str, path: str, what: str, *, attempts: int = 3, **kwargs: Any) -> dict[str, Any]:
    """One API call, retried with back-off on 429 and 5xx (Sarvam's guidance), never on 4xx."""
    settings = get_settings()
    delay = 2.0
    for attempt in range(1, attempts + 1):
        files = kwargs.get("files")
        if files:  # rewind uploaded files before a retry
            for value in files.values():
                handle = value[1]
                if hasattr(handle, "seek"):
                    handle.seek(0)
        try:
            response = httpx.request(method, BASE_URL + path, headers=_headers(), timeout=settings.sarvam_timeout_seconds, **kwargs)
            _raise_for(response, what)
            return response.json()
        except SarvamError as exc:
            if not exc.retryable or attempt == attempts:
                raise
        except httpx.TimeoutException as exc:
            if attempt == attempts:
                raise SarvamError(f"Sarvam {what} timed out after {settings.sarvam_timeout_seconds} seconds. Try again.", retryable=True) from exc
        except httpx.HTTPError as exc:
            if attempt == attempts:
                raise SarvamError(f"Sarvam could not be reached ({type(exc).__name__}). Check the internet connection and try again.", retryable=True) from exc
        except ValueError as exc:
            raise SarvamError(f"Sarvam {what} returned an unreadable answer.") from exc
        time.sleep(delay)
        delay *= 2
    raise SarvamError(f"Sarvam {what} failed.")  # pragma: no cover


# ---- speech-to-text --------------------------------------------------------------------------------


def wav_seconds(path: Path) -> float | None:
    """Length of a WAV file, read from its header; None for other formats or unreadable files."""
    try:
        with wave.open(str(path), "rb") as w:
            return w.getnframes() / float(w.getframerate())
    except (wave.Error, EOFError, OSError, ZeroDivisionError):
        return None


def check_format(path: Path) -> str:
    ext = path.suffix.lower().lstrip(".")
    if ext not in STT_FORMATS:
        raise SarvamError(
            f"Sarvam speech-to-text cannot read .{ext} files. Upload the recording as MP3, WAV, M4A, OGG, OPUS, AAC, FLAC or MP4, or type the transcript."
        )
    return ext


def _segments(body: dict[str, Any]) -> list[dict[str, Any]]:
    out = [{"start": s.get("start"), "end": s.get("end"), "text": (s.get("text") or "").strip()} for s in body.get("segments") or []]
    if not out and isinstance(body.get("timestamps"), dict):
        ts = body["timestamps"]
        words, starts, ends = ts.get("words") or [], ts.get("start_time_seconds") or [], ts.get("end_time_seconds") or []
        out = [{"start": s, "end": e, "text": str(w).strip()} for w, s, e in zip(words, starts, ends, strict=False)]
    diarized = (body.get("diarized_transcript") or {}).get("entries") or []
    if not out and diarized:
        out = [{"start": d.get("start_time_seconds"), "end": d.get("end_time_seconds"), "text": (d.get("transcript") or "").strip(), "speaker": d.get("speaker_id")} for d in diarized]
    return [s for s in out if s["text"]]


def _result(body: dict[str, Any], model: str, how: str) -> TranscriptionResult:
    text = (body.get("transcript") or "").strip()
    if not text:
        raise SarvamError("Sarvam found no speech in this recording.")
    prob = body.get("language_probability")
    return TranscriptionResult(
        text=text,
        language=normalise_language(body.get("language_code")),
        segments=_segments(body),
        provider=f"sarvam:{model}{how}",
        language_probability=float(prob) if isinstance(prob, int | float) else None,
    )


def transcribe_short(path: Path, language: str | None) -> TranscriptionResult:
    """Recordings of up to 30 seconds. Raises RecordingTooLong for longer ones."""
    check_format(path)
    model = get_settings().sarvam_stt_model
    data = {"model": model, "mode": "transcribe", "language_code": normalise_language(language) or "unknown"}
    with path.open("rb") as fh:
        body = _request("POST", "/speech-to-text", "speech-to-text", data=data, files={"file": (path.name, fh)})
    return _result(body, model, "")


@dataclass
class BatchJob:
    job_id: str
    file_name: str
    extra: dict[str, Any] = field(default_factory=dict)


def start_batch(path: Path, language: str | None) -> BatchJob:
    """Create a Batch API job for one recording, upload it and start it. Returns the job to poll."""
    check_format(path)
    model = get_settings().sarvam_stt_model
    params = {"model": model, "mode": "transcribe", "language_code": normalise_language(language) or "unknown",
              "timestamp_granularity": "segment"}
    job = _request("POST", "/speech-to-text/job/v1", "batch job creation", json={"job_parameters": params})
    job_id = str(job.get("job_id") or "")
    if not job_id:
        raise SarvamError("Sarvam did not return a batch job ID.")
    name = re.sub(r"[^A-Za-z0-9._-]+", "_", path.name)[-100:] or "recording"
    links = _request("POST", "/speech-to-text/job/v1/upload-files", "batch upload link", json={"job_id": job_id, "files": [name]})
    url = ((links.get("upload_urls") or {}).get(name) or {}).get("file_url")
    if not url:
        raise SarvamError("Sarvam did not return an upload link for the recording.")
    # The link is a pre-signed storage URL: it carries its own authorisation, so the API key is not sent there.
    try:
        with path.open("rb") as fh:
            put = httpx.put(url, content=fh, headers={"Content-Type": "application/octet-stream"}, timeout=max(300, get_settings().sarvam_timeout_seconds))
    except httpx.HTTPError as exc:
        raise SarvamError(f"Uploading the recording to Sarvam failed ({type(exc).__name__}).", retryable=True) from exc
    if not put.is_success:
        raise SarvamError(f"Uploading the recording to Sarvam failed (HTTP {put.status_code}).", status=put.status_code)
    _request("POST", f"/speech-to-text/job/v1/{job_id}/start", "batch job start")
    return BatchJob(job_id=job_id, file_name=name)


def batch_status(job_id: str) -> dict[str, Any]:
    return _request("GET", f"/speech-to-text/job/v1/{job_id}/status", "batch job status")


def wait_for_batch(job_id: str, *, poll_seconds: float = 5.0, sleep: Callable[[float], None] = time.sleep) -> TranscriptionResult:
    """Poll a batch job until it finishes, then download and read its transcript."""
    settings = get_settings()
    deadline = time.monotonic() + settings.sarvam_batch_timeout_minutes * 60
    while True:
        status = batch_status(job_id)
        state = str(status.get("job_state") or "").lower()
        if state in {"completed", "partiallycompleted", "failed"}:
            break
        if time.monotonic() > deadline:
            raise SarvamError(
                f"Sarvam had not finished the recording after {settings.sarvam_batch_timeout_minutes} minutes. "
                "Use 'Check transcription again' later: the job keeps running at Sarvam.", retryable=True
            )
        sleep(poll_seconds)
    details = status.get("job_details") or []
    outputs = [o.get("file_name") for d in details if d.get("state") == "Success" for o in d.get("outputs") or [] if o.get("file_name")]
    if not outputs:
        reason = next((d.get("error_message") for d in details if d.get("error_message")), None) or status.get("error_message")
        # Sarvam's own error message describes the audio, not the key; it is still shortened.
        raise SarvamError("Sarvam could not transcribe the recording" + (f": {str(reason)[:300]}" if reason else "."))
    links = _request("POST", "/speech-to-text/job/v1/download-files", "batch result link", json={"job_id": job_id, "files": outputs[:1]})
    url = ((links.get("download_urls") or {}).get(outputs[0]) or {}).get("file_url")
    if not url:
        raise SarvamError("Sarvam did not return a download link for the transcript.")
    try:
        got = httpx.get(url, timeout=settings.sarvam_timeout_seconds)
        got.raise_for_status()
        body = json.loads(got.content.decode("utf-8"))
    except (httpx.HTTPError, ValueError) as exc:
        raise SarvamError(f"Downloading the transcript from Sarvam failed ({type(exc).__name__}).", retryable=True) from exc
    return _result(body, get_settings().sarvam_stt_model, " (batch)")


# ---- text --------------------------------------------------------------------------------------------


def identify_language(text: str) -> str | None:
    """The language of written text (Sarvam text-lid, 11 languages), or None if Sarvam cannot tell."""
    sample = text.strip()[:LID_MAX_CHARS]
    if not sample:
        return None
    body = _request("POST", "/text-lid", "language detection", json={"input": sample})
    return normalise_language(body.get("language_code"))


_SENTENCE_END = re.compile(r"(?<=[.!?।॥\n])\s+")


def split_text(text: str, limit: int) -> list[str]:
    """Split text into pieces of at most `limit` characters, at sentence ends where possible.

    Joining the pieces gives back the whole text (apart from the whitespace at the cuts): nothing is dropped."""
    pieces: list[str] = []
    current = ""
    for sentence in _SENTENCE_END.split(text.strip()):
        while len(sentence) > limit:  # a very long sentence: cut at the last space, else hard
            cut = sentence.rfind(" ", 0, limit)
            cut = cut if cut > limit // 2 else limit
            head, sentence = sentence[:cut].rstrip(), sentence[cut:].lstrip()
            if current:
                pieces.append(current)
                current = ""
            pieces.append(head)
        if not sentence:
            continue
        joined = f"{current} {sentence}" if current else sentence
        if len(joined) <= limit:
            current = joined
        else:
            pieces.append(current)
            current = sentence
    if current:
        pieces.append(current)
    return [p for p in pieces if p.strip()]


@dataclass
class TranslationResult:
    text: str
    source_language: str
    provider: str
    pieces: int


def translate_to_english(text: str, source_language: str) -> TranslationResult:
    """Translate the whole text into English, piece by piece. Every piece must come back translated."""
    model = get_settings().sarvam_translate_model
    limit = TRANSLATE_LIMITS.get(model, 1000)
    source = normalise_language(source_language)
    if not source or source not in LANGUAGES:
        raise SarvamError(f"Sarvam cannot translate from '{source_language}'. Choose the statement's language.")
    if source == ENGLISH:
        raise SarvamError("The statement is in English; it needs no translation.")
    out: list[str] = []
    paragraphs = re.split(r"\n\s*\n", text.strip())
    count = 0
    for para in paragraphs:
        translated: list[str] = []
        for piece in split_text(para, limit):
            body = _request("POST", "/translate", "translation", json={
                "input": piece, "source_language_code": source, "target_language_code": ENGLISH, "model": model, "mode": "formal",
            })
            result = (body.get("translated_text") or "").strip()
            if not result:
                raise SarvamError("Sarvam returned an empty translation for part of the statement. Nothing was saved.")
            translated.append(result)
            count += 1
        out.append(" ".join(translated))
    return TranslationResult(text="\n\n".join(out), source_language=source, provider=f"sarvam:{model}", pieces=count)
