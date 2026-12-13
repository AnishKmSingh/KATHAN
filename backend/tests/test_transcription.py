"""Speech-to-text. The OpenAI API is replaced by a stand-in: these tests never send audio or cost money."""

import httpx
import pytest
from fastapi.testclient import TestClient
from pydantic import SecretStr

from tests.test_workflow import _create_case

SPOKEN = "I reached home at 11 PM. I did not call Vikram."


class FakeOpenAI:
    def __init__(self) -> None:
        self.calls: list[dict] = []
        self.status = 200
        self.body: dict = {"text": f" {SPOKEN} ", "language": "english", "segments": [{"start": 0.0, "end": 2.5, "text": " I reached home at 11 PM."}]}
        self.during = lambda: None

    def post(self, url: str, **kw) -> httpx.Response:  # noqa: ANN003
        self.calls.append({"url": url, "data": kw["data"], "filename": kw["files"]["file"][0], "audio": kw["files"]["file"][1].read()})
        self.during()
        return httpx.Response(self.status, json=self.body, request=httpx.Request("POST", url))


@pytest.fixture()
def openai(monkeypatch: pytest.MonkeyPatch) -> FakeOpenAI:
    from app.ai import transcription
    from app.core.config import get_settings

    fake = FakeOpenAI()
    monkeypatch.setattr(transcription.httpx, "post", fake.post)
    monkeypatch.setattr(get_settings(), "stt_provider", "openai")
    monkeypatch.setattr(get_settings(), "openai_api_key", SecretStr("sk-test-only"))
    return fake


def _upload(client: TestClient, name: str = "interview.mp3", language: str = "en") -> dict:
    cid = _create_case(client)["id"]
    r = client.post(f"/api/cases/{cid}/statements", data={"title": "Recorded interview", "language": language}, files={"file": (name, b"audio-bytes", "audio/mpeg")})
    assert r.status_code == 201, r.text
    return r.json()


def test_recording_is_transcribed_and_labelled(client: TestClient, openai: FakeOpenAI) -> None:
    st = _upload(client)
    assert (st["text"], st["text_status"], st["transcription_status"]) == (SPOKEN, "transcribed", "completed")
    assert st["transcription_provider"] == "openai:whisper-1"
    assert st["text_reviewed"] is False  # a person must still check it
    assert st["transcript_segments"] == [{"start": 0.0, "end": 2.5, "text": "I reached home at 11 PM."}]
    assert openai.calls[0]["audio"] == b"audio-bytes" and openai.calls[0]["filename"] == "interview.mp3"
    assert openai.calls[0]["data"]["language"] == "en"
    r = client.patch(f"/api/statements/{st['id']}", json={"text_reviewed": True})
    assert r.json()["text_reviewed"] is True and r.json()["text"] == SPOKEN
    # Claims can be extracted from the transcript like from any other statement.
    assert client.post(f"/api/statements/{st['id']}/extract-claims").json()["claims_created"] > 0


def test_hindi_is_stored_as_a_language_code(client: TestClient, openai: FakeOpenAI) -> None:
    openai.body = {"text": "मैं ग्यारह बजे घर पहुँचा।", "language": "hindi", "segments": []}
    st = _upload(client, language="hi")
    assert (st["language"], st["text"]) == ("hi", "मैं ग्यारह बजे घर पहुँचा।")


@pytest.mark.parametrize("status,expected", [(401, "API key"), (429, "credit"), (500, "HTTP 500")])
def test_failure_is_explained_without_leaking_the_key_and_can_be_retried(client: TestClient, openai: FakeOpenAI, status: int, expected: str) -> None:
    good, openai.status = openai.body, status
    openai.body = {"error": {"message": "Incorrect API key provided: sk-te**only"}}
    st = _upload(client)
    assert (st["transcription_status"], st["text"]) == ("failed", "")
    assert expected in st["transcription_error"] and "sk-" not in st["transcription_error"]

    openai.status, openai.body = 200, good
    r = client.post(f"/api/statements/{st['id']}/transcribe")
    assert (r.json()["transcription_status"], r.json()["text"], r.json()["transcription_error"]) == ("completed", SPOKEN, None)


def test_silence_is_not_a_finished_transcript(client: TestClient, openai: FakeOpenAI) -> None:
    openai.body = {"text": "  ", "language": "english", "segments": []}
    st = _upload(client)
    assert st["transcription_status"] == "failed" and "No speech" in st["transcription_error"]


def test_unsupported_format_is_kept_but_not_sent(client: TestClient, openai: FakeOpenAI) -> None:
    st = _upload(client, "clip.mov")
    assert st["transcription_status"] == "failed" and ".mov" in st["transcription_error"]
    assert openai.calls == []
    assert client.get(f"/api/statements/{st['id']}/file").content == b"audio-bytes"


def test_existing_text_is_never_replaced(client: TestClient, openai: FakeOpenAI) -> None:
    st = _upload(client)
    client.patch(f"/api/statements/{st['id']}", json={"text": "Corrected by hand."})
    assert client.post(f"/api/statements/{st['id']}/transcribe").status_code == 422
    assert len(openai.calls) == 1  # not sent (or paid for) again
    assert client.get(f"/api/statements/{st['id']}").json()["text"] == "Corrected by hand."


def test_text_typed_during_transcription_is_kept(client: TestClient, openai: FakeOpenAI) -> None:
    good, openai.status = openai.status, 500
    st = _upload(client)
    openai.status = good
    openai.during = lambda: client.patch(f"/api/statements/{st['id']}", json={"text": "Typed meanwhile."})
    assert client.post(f"/api/statements/{st['id']}/transcribe").status_code == 409
    assert client.get(f"/api/statements/{st['id']}").json()["text"] == "Typed meanwhile."
