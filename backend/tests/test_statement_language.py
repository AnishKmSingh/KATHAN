"""Indian-language statements: Sarvam speech-to-text, translation, review and edit history.

Sarvam is replaced by a stand-in that records each request: these tests never send anything or cost money.
The stand-in's answers are clearly test data; the real API is tested separately (see the test report).
"""

import hashlib
import io
import shutil
import subprocess
import wave
from pathlib import Path

import httpx
import pytest
from fastapi.testclient import TestClient
from pydantic import SecretStr

from app.ai.sarvam import prepare_audio as _REAL_PREPARE
from tests.test_workflow import _create_case

MALAYALAM = "ഞാൻ രാത്രി പതിനൊന്ന് മണിക്ക് വീട്ടിലെത്തി."
ENGLISH = "I reached home at eleven at night."


class FakeSarvam:
    """Answers like the documented Sarvam endpoints. `fail` maps a path to (status, error code)."""

    def __init__(self) -> None:
        self.calls: list[tuple[str, str, dict]] = []
        self.fail: dict[str, tuple[int, str, str]] = {}
        self.fail_times: dict[str, int] = {}
        self.stt = {"request_id": "r1", "transcript": MALAYALAM, "language_code": "ml-IN", "language_probability": 0.97}
        self.lid = "ml-IN"
        self.too_long = False
        self.uploaded: bytes | None = None
        self.states = ["Running", "Completed"]
        self.duration = 10.0  # length the stand-in audio extraction reports for non-WAV files
        self.no_audio = False
        self.prepared: list[Path] = []

    def prepare_audio(self, source: Path, workdir: Path):  # noqa: ANN201
        """Stand-in for the ffmpeg step: copies the bytes (so tests can compare them) and reports a length."""
        from app.ai import sarvam as client

        if self.no_audio:
            raise client.SarvamError("This file has no audio track, so there is nothing to transcribe.")
        out = workdir / "statement_audio.wav"
        out.write_bytes(source.read_bytes())
        self.prepared.append(out)
        seconds = _wav_seconds(source.read_bytes())
        return client.PreparedAudio(path=out, seconds=seconds if seconds is not None else self.duration,
                                    sha256=hashlib.sha256(out.read_bytes()).hexdigest(), settings="test stand-in")

    def _answer(self, method: str, url: str, status: int, body: dict) -> httpx.Response:
        return httpx.Response(status, json=body, request=httpx.Request(method, url))

    def request(self, method: str, url: str, **kw) -> httpx.Response:  # noqa: ANN003
        path = url.removeprefix("https://api.sarvam.ai")
        info = {"headers": kw.get("headers"), "data": kw.get("data"), "json": kw.get("json")}
        if kw.get("files"):
            info["filename"] = kw["files"]["file"][0]
            info["audio"] = kw["files"]["file"][1].read()
        self.calls.append((method, path, info))
        key = next((k for k in self.fail if path.startswith(k)), None)
        if key and self.fail_times.get(key, 99) > 0:
            self.fail_times[key] = self.fail_times.get(key, 99) - 1
            status, code, message = self.fail[key]
            return self._answer(method, url, status, {"error": {"code": code, "message": message}})
        if path == "/speech-to-text":
            if self.too_long:
                return self._answer(method, url, 400, {"error": {"code": "invalid_request_error", "message": "Audio duration exceeds the maximum limit of 30 seconds"}})
            return self._answer(method, url, 200, self.stt)
        if path == "/text-lid":
            return self._answer(method, url, 200, {"request_id": "r", "language_code": self.lid, "script_code": "Mlym"})
        if path == "/translate":
            text = kw["json"]["input"]
            return self._answer(method, url, 200, {"request_id": "r", "translated_text": f"[EN] {text}", "source_language_code": kw["json"]["source_language_code"]})
        if path == "/speech-to-text/job/v1":
            return self._answer(method, url, 202, {"job_id": "job-1", "job_state": "Accepted", "storage_container_type": "Azure_V1"})
        if path == "/speech-to-text/job/v1/upload-files":
            name = kw["json"]["files"][0]
            return self._answer(method, url, 200, {"job_id": "job-1", "upload_urls": {name: {"file_url": "https://blob.test/in?sas=1"}}})
        if path == "/speech-to-text/job/v1/job-1/start":
            return self._answer(method, url, 200, {"job_id": "job-1", "job_state": "Pending"})
        if path == "/speech-to-text/job/v1/job-1/status":
            state = self.states.pop(0) if len(self.states) > 1 else self.states[0]
            details = [{"state": "Success", "inputs": [{"file_name": "a.wav"}], "outputs": [{"file_name": "0.json"}]}] if state == "Completed" else []
            return self._answer(method, url, 200, {"job_id": "job-1", "job_state": state, "job_details": details})
        if path == "/speech-to-text/job/v1/download-files":
            return self._answer(method, url, 200, {"job_id": "job-1", "download_urls": {"0.json": {"file_url": "https://blob.test/out?sas=1"}}})
        raise AssertionError(f"unexpected Sarvam call {method} {path}")

    def put(self, url: str, **kw) -> httpx.Response:  # noqa: ANN003
        self.calls.append(("PUT", url, {"headers": kw.get("headers")}))
        self.uploaded = kw["content"].read()
        return httpx.Response(201, request=httpx.Request("PUT", url))

    def get(self, url: str, **kw) -> httpx.Response:  # noqa: ANN003
        self.calls.append(("GET", url, {}))
        body = {"transcript": MALAYALAM + " " + MALAYALAM, "language_code": "ml-IN",
                "timestamps": {"words": [MALAYALAM, MALAYALAM], "start_time_seconds": [0.0, 31.0], "end_time_seconds": [4.0, 35.0]}}
        return httpx.Response(200, content=__import__("json").dumps(body).encode(), request=httpx.Request("GET", url))

    def paths(self) -> list[str]:
        return [p for _, p, _ in self.calls]


@pytest.fixture()
def sarvam(monkeypatch: pytest.MonkeyPatch) -> FakeSarvam:
    from app.ai import sarvam as client
    from app.core.config import get_settings
    from app.services import statement_language

    fake = FakeSarvam()
    monkeypatch.setattr(client.httpx, "request", fake.request)
    monkeypatch.setattr(client.httpx, "put", fake.put)
    monkeypatch.setattr(client.httpx, "get", fake.get)
    monkeypatch.setattr(client.time, "sleep", lambda _s: None)
    monkeypatch.setattr(client, "prepare_audio", fake.prepare_audio)
    monkeypatch.setattr(get_settings(), "sarvam_api_key", SecretStr("sarvam-test-key-only"))
    monkeypatch.setattr(statement_language, "spawn", statement_language.process)  # run the background work at once
    return fake


def _wav_seconds(data: bytes) -> float | None:
    try:
        with wave.open(io.BytesIO(data), "rb") as w:
            return w.getnframes() / float(w.getframerate())
    except (wave.Error, EOFError):
        return None


def _wav(seconds: float) -> bytes:
    buf = io.BytesIO()
    with wave.open(buf, "wb") as w:
        w.setnchannels(1)
        w.setsampwidth(2)
        w.setframerate(8000)
        w.writeframes(b"\x00\x00" * int(8000 * seconds))
    return buf.getvalue()


def _add(client: TestClient, *, text: str | None = None, file: tuple[str, bytes, str] | None = None, language: str = "auto") -> dict:
    cid = _create_case(client)["id"]
    r = client.post(f"/api/cases/{cid}/statements", data={"title": "Complainant statement", "language": language, **({"text": text} if text else {})},
                    files={"file": file} if file else None)
    assert r.status_code == 201, r.text
    return client.get(f"/api/statements/{r.json()['id']}").json()


# ---- written statements ------------------------------------------------------------------------------


def test_typed_malayalam_is_detected_and_translated_but_labelled_as_machine_work(client: TestClient, sarvam: FakeSarvam) -> None:
    st = _add(client, text=MALAYALAM)
    assert st["text"] == MALAYALAM  # the original script is kept as typed
    assert (st["language"], st["language_source"], st["language_name"]) == ("ml-IN", "detected", "Malayalam")
    assert st["translation_status"] == "completed" and st["translation_text"] == f"[EN] {MALAYALAM}"
    assert st["translation_label"] == "AI-generated translation – Pending Investigator Review"
    assert st["translation_reviewed"] is False and st["processing"] is False
    assert sarvam.paths() == ["/text-lid", "/translate"]  # written text never goes to speech-to-text
    tr = sarvam.calls[1][2]["json"]
    assert (tr["source_language_code"], tr["target_language_code"], tr["model"]) == ("ml-IN", "en-IN", "sarvam-translate:v1")
    assert sarvam.calls[0][2]["headers"] == {"api-subscription-key": "sarvam-test-key-only"}
    versions = client.get(f"/api/statements/{st['id']}/versions").json()
    assert [(v["kind"], v["version"], v["origin"]) for v in versions] == [("original", 1, "typed"), ("translation", 1, "machine:sarvam:sarvam-translate:v1")]
    assert versions[1]["source_sha256"] == hashlib.sha256(MALAYALAM.encode()).hexdigest()  # traceable to the exact original


def test_a_chosen_language_is_used_without_detection(client: TestClient, sarvam: FakeSarvam) -> None:
    st = _add(client, text="நான் இரவு பதினொரு மணிக்கு வீட்டுக்கு வந்தேன்.", language="ta-IN")
    assert (st["language"], st["language_source"]) == ("ta-IN", "manual")
    assert sarvam.paths() == ["/translate"]


def test_english_needs_no_translation(client: TestClient, sarvam: FakeSarvam) -> None:
    sarvam.lid = "en-IN"
    st = _add(client, text=ENGLISH)
    assert (st["language"], st["translation_status"], st["translation_text"]) == ("en-IN", "not_needed", "")
    assert sarvam.paths() == ["/text-lid"]


def test_undetectable_language_asks_the_investigator(client: TestClient, sarvam: FakeSarvam) -> None:
    sarvam.lid = None
    st = _add(client, text="ꯑꯩ ꯌꯨꯝꯗ ꯂꯥꯛꯈꯤ")
    assert st["translation_status"] == "needs_language" and "Choose" in st["translation_error"]
    r = client.post(f"/api/statements/{st['id']}/translate", json={"language": "mni-IN"})
    assert r.status_code == 200, r.text
    assert (r.json()["language"], r.json()["language_source"], r.json()["translation_status"]) == ("mni-IN", "manual", "completed")


def test_a_txt_upload_is_extracted_then_translated_and_its_file_kept(client: TestClient, sarvam: FakeSarvam) -> None:
    raw = MALAYALAM.encode("utf-8")
    st = _add(client, file=("statement_ml.txt", raw, "text/plain"))
    assert (st["source_type"], st["text"], st["translation_status"]) == ("txt", MALAYALAM, "completed")
    assert st["sha256"] == hashlib.sha256(raw).hexdigest()
    assert client.get(f"/api/statements/{st['id']}/file").content == raw
    assert "/speech-to-text" not in sarvam.paths()


def test_long_text_is_translated_in_parts_and_nothing_is_dropped(client: TestClient, sarvam: FakeSarvam) -> None:
    sentences = [f"വാക്യം {i} ഇവിടെ അവസാനിക്കുന്നു." for i in range(200)]
    st = _add(client, text=" ".join(sentences), language="ml-IN")
    parts = [c[2]["json"]["input"] for c in sarvam.calls if c[1] == "/translate"]
    assert len(parts) > 1 and all(len(p) <= 2000 for p in parts)
    assert " ".join(parts) == " ".join(sentences)
    assert st["translation_text"] == " ".join(f"[EN] {p}" for p in parts)


def test_split_text_keeps_every_character() -> None:
    from app.ai.sarvam import split_text

    text = "ക" * 4500 + " അവസാനം. " + "തുടർച്ച " * 300
    parts = split_text(text, 2000)
    assert all(len(p) <= 2000 for p in parts)
    assert "".join(parts).replace(" ", "") == text.strip().replace(" ", "")


# ---- recordings --------------------------------------------------------------------------------------


def test_short_recording_is_transcribed_in_its_script_and_translated(client: TestClient, sarvam: FakeSarvam) -> None:
    audio = _wav(5)
    st = _add(client, file=("voice_note.wav", audio, "audio/wav"))
    assert (st["text"], st["text_status"], st["transcription_status"]) == (MALAYALAM, "transcribed", "completed")
    assert st["transcription_provider"] == "sarvam:saaras:v4"
    assert (st["language"], st["language_source"], st["language_confidence"]) == ("ml-IN", "detected", 0.97)
    assert st["translation_status"] == "completed" and st["text_reviewed"] is False
    method, path, info = sarvam.calls[0]
    assert (path, info["data"]["language_code"], info["data"]["mode"], info["data"]["model"]) == ("/speech-to-text", "unknown", "transcribe", "saaras:v4")
    assert info["audio"] == audio  # (the stand-in passes bytes through; the real step sends the extracted WAV)
    assert info["filename"] == "statement_audio.wav"
    # The original recording is preserved byte for byte and can be played back.
    assert client.get(f"/api/statements/{st['id']}/file").content == audio
    check = client.post(f"/api/statements/{st['id']}/verify-original").json()
    assert check["result"] == "intact" and check["current_sha256"] == hashlib.sha256(audio).hexdigest() == st["sha256"]


def test_a_long_recording_goes_to_the_batch_api_and_is_never_cut(client: TestClient, sarvam: FakeSarvam) -> None:
    audio = _wav(45)
    st = _add(client, file=("interview.wav", audio, "audio/wav"), language="ml-IN")
    assert "/speech-to-text" not in sarvam.paths()  # the WAV header says 45 s: straight to the Batch API
    assert sarvam.uploaded == audio  # the whole recording, unchanged
    put = next(c for c in sarvam.calls if c[0] == "PUT")
    assert "api-subscription-key" not in (put[2]["headers"] or {})  # the key never goes to the storage link
    assert st["transcription_provider"] == "sarvam:saaras:v4 (batch)"
    assert st["text"] == MALAYALAM + " " + MALAYALAM
    assert [s["start"] for s in st["transcript_segments"]] == [0.0, 31.0]
    job = next(c for c in sarvam.calls if c[1] == "/speech-to-text/job/v1")[2]["json"]["job_parameters"]
    assert (job["language_code"], job["mode"]) == ("ml-IN", "transcribe")


def test_a_format_without_a_readable_length_falls_back_to_batch_when_sarvam_says_too_long(client: TestClient, sarvam: FakeSarvam) -> None:
    sarvam.too_long = True
    st = _add(client, file=("call.mp3", b"ID3-mp3-bytes", "audio/mpeg"))
    assert sarvam.paths()[:2] == ["/speech-to-text", "/speech-to-text/job/v1"]
    assert st["transcription_status"] == "completed" and st["text"]


@pytest.mark.parametrize("status,code,expected", [
    (403, "invalid_api_key_error", "API key"), (402, "insufficient_quota_error", "credit"), (500, "internal_server_error", "HTTP 500"),
])
def test_stt_failure_is_explained_without_the_key_and_can_be_retried(client: TestClient, sarvam: FakeSarvam, status: int, code: str, expected: str) -> None:
    sarvam.fail["/speech-to-text"] = (status, code, "key sarvam-test-key-only rejected")
    st = _add(client, file=("note.wav", _wav(3), "audio/wav"))
    assert (st["transcription_status"], st["text"], st["translation_status"]) == ("failed", "", "not_applicable")
    assert expected in st["transcription_error"] and "sarvam-test-key-only" not in st["transcription_error"]
    tries = sarvam.paths().count("/speech-to-text")
    assert tries == (3 if status >= 500 else 1)  # 5xx is retried, 4xx is not
    sarvam.fail.clear()
    r = client.post(f"/api/statements/{st['id']}/transcribe")
    assert r.status_code == 200, r.text
    st = client.get(f"/api/statements/{st['id']}").json()
    assert (st["transcription_status"], st["text"], st["translation_status"]) == ("completed", MALAYALAM, "completed")


def test_a_rate_limit_is_retried(client: TestClient, sarvam: FakeSarvam) -> None:
    sarvam.fail["/translate"] = (429, "rate_limit_exceeded_error", "slow down")
    sarvam.fail_times["/translate"] = 1
    st = _add(client, text=MALAYALAM, language="ml-IN")
    assert st["translation_status"] == "completed"
    assert sarvam.paths().count("/translate") == 2


def test_translation_failure_keeps_the_original_and_can_be_retried(client: TestClient, sarvam: FakeSarvam) -> None:
    sarvam.fail["/translate"] = (422, "unprocessable_entity_error", "bad")
    st = _add(client, text=MALAYALAM, language="ml-IN")
    assert (st["text"], st["translation_status"], st["translation_text"]) == (MALAYALAM, "failed", "")
    assert "HTTP 422" in st["translation_error"]
    sarvam.fail.clear()
    r = client.post(f"/api/statements/{st['id']}/translate", json={})
    assert r.json()["translation_status"] == "completed"


def test_network_failure_and_timeout(client: TestClient, sarvam: FakeSarvam, monkeypatch: pytest.MonkeyPatch) -> None:
    from app.ai import sarvam as client_mod

    def boom(*_a, **_k):  # noqa: ANN002, ANN003, ANN202
        raise httpx.ConnectTimeout("timed out")

    monkeypatch.setattr(client_mod.httpx, "request", boom)
    st = _add(client, text=MALAYALAM, language="ml-IN")
    assert st["translation_status"] == "failed" and "timed out" in st["translation_error"]


def test_a_file_without_audio_is_refused_clearly(client: TestClient, sarvam: FakeSarvam) -> None:
    sarvam.no_audio = True
    st = _add(client, file=("clip.mov", b"\x00\x00\x00\x14ftypqt  ", "video/quicktime"))
    assert st["transcription_status"] == "failed" and "no audio track" in st["transcription_error"]
    assert sarvam.calls == []


def test_a_42_second_video_goes_to_batch_by_its_measured_length(client: TestClient, sarvam: FakeSarvam) -> None:
    """The case that failed for real: Arjun_audio.mp4, 42.6 s of H.264 video with AAC audio."""
    sarvam.duration = 42.6
    video = b"\x00\x00\x00\x18ftypisom" + b"\x01" * 2048
    st = _add(client, file=("Arjun_audio.mp4", video, "video/mp4"))
    assert st["source_type"] == "video" and st["transcription_status"] == "completed"
    assert "/speech-to-text" not in sarvam.paths()  # never tried the 30-second endpoint
    assert sarvam.uploaded == video  # (the stand-in copies bytes; the real step sends the extracted FLAC)
    assert all(not p.exists() for p in sarvam.prepared)  # the working copy is deleted
    assert client.get(f"/api/statements/{st['id']}/file").content == video  # the original is untouched
    done = next(e for e in client.get(f"/api/audit?case_id={st['case_id']}&limit=50").json()["items"] if e["summary"].startswith("Transcribed"))
    assert done["details"]["route"] == "batch" and done["details"]["sent_audio_seconds"] == 42.6


def test_sarvams_own_error_text_is_kept_without_the_key(client: TestClient, sarvam: FakeSarvam) -> None:
    sarvam.fail["/speech-to-text"] = (400, "invalid_request_error", "Unsupported audio for key sarvam-test-key-only")
    st = _add(client, file=("note.wav", _wav(3), "audio/wav"))
    assert 'Sarvam said: "Unsupported audio for key [key removed]"' in st["transcription_error"]
    assert "sarvam-test-key-only" not in st["transcription_error"]


def test_without_a_sarvam_key_nothing_is_sent(client: TestClient) -> None:
    st = _add(client, text=MALAYALAM, language="ml-IN")
    assert (st["translation_status"], st["text"]) == ("unavailable", MALAYALAM)
    assert client.post(f"/api/statements/{st['id']}/translate", json={}).status_code == 422


# ---- investigator review -----------------------------------------------------------------------------


def test_investigator_corrects_and_reviews_with_full_history(client: TestClient, sarvam: FakeSarvam) -> None:
    st = _add(client, file=("voice.wav", _wav(4), "audio/wav"))
    sid = st["id"]
    # 1. Correct the transcript (a mis-heard word) and mark it checked.
    fixed = MALAYALAM.replace("പതിനൊന്ന്", "പത്ത്")
    r = client.patch(f"/api/statements/{sid}", json={"text": fixed, "text_reviewed": True})
    assert r.status_code == 200 and r.json()["text"] == fixed and r.json()["text_reviewed_by"] == "Test Investigator"
    assert r.json()["translation_outdated"] is True  # the translation was made from the old text
    # 2. Correct the English translation and save it as reviewed.
    r = client.patch(f"/api/statements/{sid}/translation", json={"text": "I reached home at ten at night.", "reviewed": True, "note": "Hour corrected"})
    body = r.json()
    assert (body["translation_text"], body["translation_reviewed"], body["translation_reviewed_by"]) == ("I reached home at ten at night.", True, "Test Investigator")
    assert body["translation_label"] == "Reviewed by an investigator – not a certified translation"
    # 3. A new machine translation must not silently replace the reviewed one.
    assert client.post(f"/api/statements/{sid}/translate", json={}).status_code == 409
    r = client.post(f"/api/statements/{sid}/translate", json={"replace_reviewed": True})
    assert r.json()["translation_reviewed"] is False and r.json()["translation_outdated"] is False
    assert r.json()["translation_label"] == "AI-generated translation – Pending Investigator Review"
    # Every version is kept: machine transcript, correction; machine translation, correction, new machine translation.
    versions = client.get(f"/api/statements/{sid}/versions").json()
    assert [(v["kind"], v["version"], v["origin"], v["reviewed"]) for v in versions] == [
        ("original", 1, "machine:sarvam:saaras:v4", False),
        ("original", 2, "investigator", True),
        ("translation", 1, "machine:sarvam:sarvam-translate:v1", False),
        ("translation", 2, "investigator", True),
        ("translation", 3, "machine:sarvam:sarvam-translate:v1", False),
    ]
    assert versions[0]["text"] == MALAYALAM and versions[3]["note"] == "Hour corrected" and versions[3]["created_by"] == "Test Investigator"
    actions = [e["action"] for e in client.get(f"/api/audit?case_id={st['case_id']}&limit=200").json()["items"]]
    assert {"statement.transcription", "statement.translation", "statement.translation_reviewed", "statement.updated"} <= set(actions)


def test_marking_reviewed_without_change_is_recorded(client: TestClient, sarvam: FakeSarvam) -> None:
    st = _add(client, text=MALAYALAM, language="ml-IN")
    r = client.patch(f"/api/statements/{st['id']}/translation", json={"reviewed": True})
    assert r.json()["translation_reviewed"] is True
    v = client.get(f"/api/statements/{st['id']}/versions").json()[-1]
    assert (v["kind"], v["reviewed"], v["note"]) == ("translation", True, "Reviewed by investigator, no change")


def test_a_tampered_original_is_reported(client: TestClient, sarvam: FakeSarvam) -> None:
    from app.db.session import get_sessionmaker
    from app.models import Statement
    from app.services import storage

    st = _add(client, file=("voice.wav", _wav(2), "audio/wav"))
    with get_sessionmaker()() as db:
        path = storage.absolute_path(db.get(Statement, st["id"]).stored_path)
    path.write_bytes(b"changed")
    assert client.post(f"/api/statements/{st['id']}/verify-original").json()["result"] == "changed"


def test_languages_list(client: TestClient) -> None:
    langs = {x["code"]: x["name"] for x in client.get("/api/statements/languages").json()}
    for code in ("ml-IN", "ta-IN", "te-IN", "kn-IN", "bn-IN", "hi-IN", "mr-IN", "gu-IN", "pa-IN", "od-IN", "as-IN", "en-IN"):
        assert code in langs
    assert len(langs) == 23


# ---- PDFs with Indian-script text stored in display order ---------------------------------------------

# Real output of the PDF reader for a Tamil Wikipedia PDF ("சென்னை" came out as "ெசன்ைன").
VISUAL_ORDER_TAMIL = "ெசன்ைன ெமட்ராஸ், மதராசப்பட்டினம் மாநகரம் ேமல் வலதுபுறத்த ல் இருந்து ேகாய ல் ெமரினா கடற்கைர"


def test_visual_order_detection() -> None:
    from app.services.statement_language import broken_indic_share, pdf_text_warning

    assert broken_indic_share(MALAYALAM + " " + MALAYALAM) == 0
    assert broken_indic_share("நான் இரவு பதினொரு மணிக்கு வீட்டுக்கு வந்தேன். சென்னை கோயில்") == 0
    assert pdf_text_warning(VISUAL_ORDER_TAMIL) is not None
    assert pdf_text_warning(ENGLISH) is None


def test_a_garbled_pdf_is_flagged_and_not_translated_until_checked(client: TestClient, sarvam: FakeSarvam, monkeypatch: pytest.MonkeyPatch) -> None:
    from app.services import statements

    monkeypatch.setattr(statements, "_pdf_text", lambda _p: VISUAL_ORDER_TAMIL)
    st = _add(client, file=("statement_ta.pdf", b"%PDF-1.4 test", "application/pdf"), language="ta-IN")
    assert st["text"] == VISUAL_ORDER_TAMIL  # kept exactly as extracted: never silently "repaired"
    assert "display order" in st["text_warning"] and st["translation_status"] == "on_hold"
    assert sarvam.calls == []  # nothing is sent until a person has checked the text
    fixed = "சென்னை மெட்ராஸ், மதராசப்பட்டினம் மாநகரம் மேல் வலதுபுறத்தில் இருந்து கோயில் மெரினா கடற்கரை"
    r = client.patch(f"/api/statements/{st['id']}", json={"text": fixed, "text_reviewed": True})
    assert r.json()["text_warning"] is None
    st = client.get(f"/api/statements/{st['id']}").json()
    assert st["translation_status"] == "completed" and sarvam.calls[0][2]["json"]["input"] == fixed


# ---- the real ffmpeg step (runs where ffmpeg is installed: the backend image) ---------------------------

needs_ffmpeg = pytest.mark.skipif(not (shutil.which("ffmpeg") and shutil.which("ffprobe")), reason="ffmpeg is not installed here")


def _make(tmp_path: Path, name: str, args: list[str]) -> Path:
    out = tmp_path / name
    subprocess.run(["ffmpeg", "-nostdin", "-v", "error", "-y", *args, str(out)], check=True, timeout=120)
    return out


def _probe(path: Path) -> str:
    return subprocess.run(["ffprobe", "-v", "error", "-show_entries", "stream=codec_type,codec_name,sample_rate,channels", "-of", "compact", str(path)],
                          capture_output=True, text=True, check=True).stdout


@needs_ffmpeg
def test_real_extraction_from_a_video_keeps_the_original(tmp_path: Path) -> None:
    from app.ai.sarvam import prepare_audio

    video = _make(tmp_path, "arjun.mp4", ["-f", "lavfi", "-i", "testsrc=size=320x240:rate=25", "-f", "lavfi", "-i", "sine=frequency=440:sample_rate=48000",
                                          "-ac", "2", "-t", "42.6", "-c:v", "libx264", "-pix_fmt", "yuv420p", "-c:a", "aac", "-shortest"])
    before = hashlib.sha256(video.read_bytes()).hexdigest()
    work = tmp_path / "work"
    work.mkdir()
    audio = prepare_audio(video, work)
    assert 42.0 <= audio.seconds <= 43.0
    info = _probe(audio.path)
    assert "codec_type=audio" in info and "codec_type=video" not in info
    assert "codec_name=pcm_s16le" in info and "sample_rate=16000" in info and "channels=1" in info
    assert hashlib.sha256(video.read_bytes()).hexdigest() == before  # the original was only read
    assert audio.sha256 == hashlib.sha256(audio.path.read_bytes()).hexdigest()


@needs_ffmpeg
def test_real_extraction_refuses_a_video_without_sound(tmp_path: Path) -> None:
    from app.ai.sarvam import SarvamError, prepare_audio

    silent = _make(tmp_path, "silent.mp4", ["-f", "lavfi", "-i", "testsrc=size=160x120:rate=10", "-t", "2", "-c:v", "libx264", "-pix_fmt", "yuv420p"])
    with pytest.raises(SarvamError, match="no audio track"):
        prepare_audio(silent, tmp_path)


@needs_ffmpeg
def test_a_long_m4a_is_measured_and_sent_to_batch(client: TestClient, sarvam: FakeSarvam, monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    from app.ai import sarvam as client_mod

    monkeypatch.setattr(client_mod, "prepare_audio", _REAL_PREPARE)  # the fixture's stand-in is replaced by the real step
    m4a = _make(tmp_path, "call.m4a", ["-f", "lavfi", "-i", "sine=frequency=300:sample_rate=44100", "-t", "45", "-c:a", "aac"])
    st = _add(client, file=("call.m4a", m4a.read_bytes(), "audio/mp4"))
    assert st["transcription_status"] == "completed" and "/speech-to-text" not in sarvam.paths()
    assert sarvam.uploaded is not None and sarvam.uploaded[:4] == b"RIFF"  # the extracted WAV, not the M4A
    put = next(c for c in sarvam.calls if c[0] == "PUT")
    assert put[2]["headers"] == {"Content-Type": "audio/wav"}  # labelled as Sarvam's SDK does


def test_an_empty_result_tells_the_investigator_what_to_do(client: TestClient, sarvam: FakeSarvam) -> None:
    """What Sarvam really returned for a 42 s recording: Success, but no transcript and no language."""
    sarvam.stt = {"request_id": "r", "transcript": "", "language_code": None, "language_probability": None}
    st = _add(client, file=("note.wav", _wav(5), "audio/wav"))
    assert st["transcription_status"] == "failed" and st["text"] == ""
    assert st["transcription_error"] == ("Sarvam returned no text and detected no language. "
                                         "If the recording contains speech, set its language and try again.")
    sarvam.stt = {"request_id": "r", "transcript": MALAYALAM, "language_code": "ml-IN"}
    client.patch(f"/api/statements/{st['id']}", json={"language": "ml-IN"})
    client.post(f"/api/statements/{st['id']}/transcribe")
    st = client.get(f"/api/statements/{st['id']}").json()
    assert (st["transcription_status"], st["language"], st["language_source"]) == ("completed", "ml-IN", "manual")
    assert [c[2]["data"]["language_code"] for c in sarvam.calls if c[1] == "/speech-to-text"][-1] == "ml-IN"
