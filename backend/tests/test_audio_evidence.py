"""MP3 audio evidence: accepted under its usual names, checked, and stored unchanged."""

import pytest
from fastapi.testclient import TestClient

from tests.test_video_evidence import _case

MP3 = b"\xff\xfb\x90\x00" + b"\x00" * 2048


def _upload(client: TestClient, case_id: str, name: str, data: bytes = MP3, category: str = "other"):  # noqa: ANN202
    return client.post(f"/api/cases/{case_id}/evidence", data={"category": category}, files={"file": (name, data, "video/mpeg")})


@pytest.mark.parametrize("name", ["call.mp3", "WhatsApp Audio.mpeg", "call.mpga", "CALL.MP3"])
@pytest.mark.parametrize("data", [MP3, b"ID3\x04" + b"\x00" * 100, b"\x00" * 10 + MP3])
def test_audio_is_stored_unchanged(client: TestClient, name: str, data: bytes) -> None:
    r = _upload(client, _case(client, "AUD-001"), name, data)
    assert r.status_code == 201, r.text
    item = r.json()
    assert item["processing_status"] == "stored_only" and item["record_count"] == 0
    assert client.get(f"/api/evidence/{item['id']}/file").content == data
    kinds = client.get("/api/dashboard").json()["evidence_distribution"]
    assert kinds["audio_video"] == 1 and kinds["document"] == 0


# An MPEG video program stream also uses .mpeg, but is not audio.
@pytest.mark.parametrize("data", [b"", b"not audio", b"\x00\x00\x01\xba" + b"\x00" * 100])
def test_other_content_is_refused(client: TestClient, data: bytes) -> None:
    r = _upload(client, _case(client, "AUD-002"), "clip.mpeg", data)
    assert r.status_code in (400, 422) and "not valid MP3" in r.text


def test_audio_is_not_video(client: TestClient) -> None:
    assert _upload(client, _case(client, "AUD-003"), "call.mp3", category="video").status_code in (400, 422)
