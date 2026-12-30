"""MP4 video evidence: upload checks, unchanged storage, playback with seeking, links to CCTV events."""

import hashlib

import pytest
from fastapi.testclient import TestClient

# The smallest thing that passes the MP4 check: a file starting with an 'ftyp' box.
MP4 = b"\x00\x00\x00\x18ftypisom\x00\x00\x02\x00isomiso2" + bytes(range(256)) * 40

EVENTS_CSV = (
    "event_id,camera_id,camera_location,recording_date,recording_start_time,recording_end_time,"
    "timestamp,offset_seconds,video_filename,event_description\n"
    "EV-1,CAM-12,Main gate,2026-03-14,23:50:00,23:59:59,2026-03-14 23:52:30,150,Gate_Camera.mp4,Two-wheeler passes\n"
    "EV-2,CAM-12,Main gate,2026-03-14,23:50:00,23:59:59,2026-03-14 23:51:00,60,gate_camera.mp4,Person at the gate\n"
    "EV-3,CAM-12,Main gate,2026-03-14,23:50:00,23:59:59,2026-03-14 23:55:00,,gate_camera.mp4,No offset given\n"
    "EV-4,CAM-99,Back door,2026-03-14,23:50:00,23:59:59,2026-03-14 23:56:00,10,other.mp4,Different video\n"
)


def _case(client: TestClient, number: str) -> str:
    r = client.post("/api/cases", json={"case_number": number, "title": "Video case", "category": "Theft", "incident_date": "2026-03-14"})
    assert r.status_code == 201, r.text
    return r.json()["id"]


def _video(client: TestClient, case_id: str, name: str = "gate_camera.mp4", data: bytes = MP4, **form: str):  # noqa: ANN202
    return client.post(
        f"/api/cases/{case_id}/evidence", data={"category": "video", **form}, files={"file": (name, data, "video/mp4")}
    )


def _events_csv(client: TestClient, case_id: str):  # noqa: ANN202
    return client.post(
        f"/api/cases/{case_id}/evidence", data={"category": "cctv"}, files={"file": ("events.csv", EVENTS_CSV.encode(), "text/csv")}
    )


def test_video_is_stored_unchanged_and_never_parsed(client: TestClient) -> None:
    case_id = _case(client, "VID-001")
    r = _video(client, case_id, camera_id="CAM-12", camera_location="Main gate", recording_started_at="2026-03-14T18:20:00Z")
    assert r.status_code == 201, r.text
    item = r.json()
    assert item["category"] == "video" and item["file_type"] == "mp4" and item["mime_type"] == "video/mp4"
    assert item["processing_status"] == "stored_only" and item["record_count"] == 0
    assert item["sha256"] == hashlib.sha256(MP4).hexdigest() and item["file_size"] == len(MP4)
    assert item["camera_id"] == "CAM-12" and item["camera_location"] == "Main gate"
    assert item["recording_started_at"].startswith("2026-03-14T18:20")
    assert client.get(f"/api/evidence/{item['id']}/file").content == MP4


def test_the_real_file_type_and_category_are_checked(client: TestClient) -> None:
    case_id = _case(client, "VID-002")
    fake = _video(client, case_id, "renamed.mp4", b"timestamp,device_id\n2026-03-14 23:00,X\n" * 5)
    assert fake.status_code == 422 and "not a valid MP4" in fake.json()["detail"]
    wrong_category = client.post(f"/api/cases/{case_id}/evidence", data={"category": "gps"}, files={"file": ("a.mp4", MP4, "video/mp4")})
    assert wrong_category.status_code == 422
    csv_as_video = client.post(f"/api/cases/{case_id}/evidence", data={"category": "video"}, files={"file": ("a.csv", b"a,b\n1,2\n", "text/csv")})
    assert csv_as_video.status_code == 422
    # MP4, MOV, AVI and MKV are accepted (tests/test_video_intelligence.py); other video formats are not.
    other_video = client.post(f"/api/cases/{case_id}/evidence", data={"category": "video"}, files={"file": ("a.webm", MP4, "video/webm")})
    assert other_video.status_code == 422


def test_video_has_its_own_size_limit(client: TestClient, monkeypatch: pytest.MonkeyPatch) -> None:
    from app.core.config import get_settings

    case_id = _case(client, "VID-003")
    monkeypatch.setattr(get_settings(), "max_upload_mb", 1)
    monkeypatch.setattr(get_settings(), "max_video_mb", 2)
    big = MP4 + b"\x00" * (1024 * 1024 + 10)  # over the 1 MB record limit, under the 2 MB video limit
    assert _video(client, case_id, data=big).status_code == 201
    too_big = _video(client, case_id, data=MP4 + b"\x00" * (2 * 1024 * 1024))
    assert too_big.status_code == 422 and "2 MB" in too_big.json()["detail"]
    csv = client.post(f"/api/cases/{case_id}/evidence", data={"category": "gps"}, files={"file": ("big.csv", b"x" * (1024 * 1024 + 10), "text/csv")})
    assert csv.status_code == 422 and "1 MB" in csv.json()["detail"]


@pytest.mark.parametrize("video_first", [True, False])
def test_events_link_by_file_name_whichever_is_uploaded_first(client: TestClient, video_first: bool) -> None:
    case_id = _case(client, f"VID-L{int(video_first)}")
    if video_first:
        video = _video(client, case_id, recording_started_at="2026-03-14T18:20:00Z").json()
        _events_csv(client, case_id)
    else:
        _events_csv(client, case_id)
        video = _video(client, case_id, recording_started_at="2026-03-14T18:20:00Z").json()

    events = client.get(f"/api/evidence/{video['id']}/video-events").json()
    # File names match regardless of letter case; the other video's event is not linked.
    assert [e["event_id"] for e in events] == ["EV-2", "EV-1", "EV-3"]
    assert [e["offset_seconds"] for e in events] == [60, 150, 300]  # EV-3: 23:55 IST minus the 23:50 IST start
    assert events[0]["camera_id"] == "CAM-12" and events[0]["location"] == "Main gate"
    assert events[0]["description"] == "Person at the gate"

    timeline = client.get(f"/api/cases/{case_id}/timeline").json()["events"]
    linked = {e["source_ref"].get("video_offset_seconds") for e in timeline if e["lane"] == "cctv" and e["source_ref"].get("video_item_id") == video["id"]}
    assert linked == {60, 150, 300}
    assert not any(e["source_ref"].get("video_item_id") and "Different video" in e["label"] for e in timeline)


def test_playback_link_supports_seeking_and_is_checked_on_every_request(client: TestClient) -> None:
    case_id = _case(client, "VID-005")
    video = _video(client, case_id).json()
    url = f"/api/evidence/{video['id']}/media"
    token = client.post(f"/api/evidence/{video['id']}/media-link").json()["token"]

    full = client.get(url, params={"token": token})
    assert full.status_code == 200 and full.content == MP4
    assert full.headers["content-type"] == "video/mp4" and full.headers["accept-ranges"] == "bytes"
    assert full.headers["content-disposition"].startswith("inline")

    part = client.get(url, params={"token": token}, headers={"Range": "bytes=100-199"})
    assert part.status_code == 206 and part.content == MP4[100:200]
    assert part.headers["content-range"] == f"bytes 100-199/{len(MP4)}"

    # No token, a wrong token, or the token of another video: refused.
    assert client.get(url).status_code == 422
    assert client.get(url, params={"token": "nonsense"}).status_code == 401
    other = _video(client, case_id, "other.mp4").json()
    assert client.get(f"/api/evidence/{other['id']}/media", params={"token": token}).status_code == 401
    # A playback link is not a sign-in token, and a sign-in token is not a playback link.
    assert client.get("/api/auth/me", headers={"Authorization": f"Bearer {token}"}).status_code == 401
    bearer = client.headers["Authorization"].removeprefix("Bearer ")
    assert client.get(url, params={"token": bearer}).status_code == 401


def test_playback_stops_after_sign_out(client: TestClient) -> None:
    case_id = _case(client, "VID-006")
    video = _video(client, case_id).json()
    token = client.post(f"/api/evidence/{video['id']}/media-link").json()["token"]
    assert client.post("/api/auth/logout").status_code == 200
    assert client.get(f"/api/evidence/{video['id']}/media", params={"token": token}).status_code == 401


def test_video_routes_refuse_non_video_items(client: TestClient) -> None:
    case_id = _case(client, "VID-007")
    csv = _events_csv(client, case_id).json()
    assert csv["processing_status"] == "processed" and csv["record_count"] == 4
    assert client.post(f"/api/evidence/{csv['id']}/media-link").status_code == 404
    assert client.get(f"/api/evidence/{csv['id']}/video-events").status_code == 404


def test_dashboard_counts_video_as_audio_video(client: TestClient) -> None:
    case_id = _case(client, "VID-008")
    before = client.get("/api/dashboard").json()["evidence_distribution"]
    _video(client, case_id)
    after = client.get("/api/dashboard").json()["evidence_distribution"]
    assert after["audio_video"] == before["audio_video"] + 1 and after["document"] == before["document"]
