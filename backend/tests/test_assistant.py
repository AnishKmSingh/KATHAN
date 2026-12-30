"""Ask KATHAN: answers come from KATHAN's own lookups, carry their sources, and never send video to the AI."""

import json

import pytest
from fastapi.testclient import TestClient

from app.core.config import get_settings
from tests.test_video_intelligence import MP4, _finish, _member, _session

ALL_CLASSES = ["person", "bicycle", "car", "motorcycle", "bus", "truck", "backpack", "handbag", "suitcase", "bottle",
               "chair", "laptop", "mouse", "keyboard", "cell phone", "book"]


def _case(client: TestClient, number: str, *, objects: bool = True) -> dict:
    from app.models import VideoJob

    case = client.post("/api/cases", json={
        "case_number": number, "title": "Laptop missing", "category": "Theft", "incident_date": "2026-12-22", "timezone": "Asia/Kolkata",
        "persons": [{"name": "Samriddh", "role": "person_of_interest"}],
    }).json()
    video = client.post(f"/api/cases/{case['id']}/evidence", data={"category": "video", "camera_id": "CAM-02",
                                                                   "recording_started_at": "2026-12-22T16:59:00+05:30"},
                        files={"file": ("audi.mp4", MP4 + number.encode(), "video/mp4")}).json()
    job = client.post(f"/api/video/videos/{video['id']}/analyse").json()
    # Three chairs in view together at 10 s; a laptop inside a person's box from 4 to 16 s.
    _finish(job["id"], [(1, "chair", 0.0, 20.0, 0.8), (2, "chair", 0.0, 20.0, 0.7), (3, "chair", 0.0, 20.0, 0.6),
                        (4, "chair", 30.0, 40.0, 0.5), (5, "person", 4.0, 16.0, 0.9), (6, "laptop", 4.0, 16.0, 0.7)])
    with _session() as db:
        db.get(VideoJob, job["id"]).stats = {"model": {"classes": ALL_CLASSES if objects else ALL_CLASSES[:6]}}
        db.commit()
    return {"case_id": case["id"], "video": video}


@pytest.fixture
def rules_only(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(get_settings(), "assistant_use_llm", False)


def _ask(c: TestClient, case_id: str, question: str, conversation_id: str | None = None) -> dict:
    r = c.post(f"/api/cases/{case_id}/assistant", json={"question": question, "conversation_id": conversation_id})
    assert r.status_code == 200, r.text
    return r.json()


def test_how_many_chairs_counts_the_most_in_view_at_once_and_links_the_moment(client: TestClient, rules_only: None) -> None:
    s = _case(client, "ASK-1")
    out = _ask(client, s["case_id"], "How many chairs are there?")
    assert out["method"] == "rules" and out["sent_to_ai"] is False
    assert "up to 3 chairs visible at once at 0:00" in out["answer"]  # 4 tracks, but never more than 3 at once
    assert "missed" in out["answer"]
    [src] = out["sources"]
    assert src["kind"] == "video" and src["evidence_id"] == s["video"]["id"] and src["appearance_id"]
    from app.models import AuditLog

    with _session() as db:
        entry = db.query(AuditLog).filter_by(action="assistant.asked", case_id=s["case_id"]).one()
        assert entry.details["question"] == "How many chairs are there?" and entry.details["lookups"] == ["count_objects"]


def test_a_laptop_is_reported_with_the_person_it_was_with_never_its_owner_or_brand(client: TestClient, rules_only: None) -> None:
    s = _case(client, "ASK-2")
    out = _ask(client, s["case_id"], "Which laptop is this, HP or Mac?")
    assert "0:04–0:16" in out["answer"] and "with tracked person" in out["answer"]
    assert "cannot show whose an object is, or its brand" in out["answer"]
    assert {src["kind"] for src in out["sources"]} == {"video"}


def test_an_old_analysis_is_not_reported_as_having_no_chairs(client: TestClient, rules_only: None) -> None:
    s = _case(client, "ASK-3", objects=False)
    out = _ask(client, s["case_id"], "How many chairs in EV-001?")
    assert "analysed before KATHAN looked for chairs" in out["answer"] and "no chair detected" not in out["answer"]


def test_the_ai_gets_only_lookup_text_and_its_citations_become_links(client: TestClient, monkeypatch: pytest.MonkeyPatch) -> None:
    from app.services import assistant

    monkeypatch.setattr(get_settings(), "assistant_use_llm", True)
    monkeypatch.setattr(get_settings(), "llm_provider", "openai")
    monkeypatch.setattr(get_settings(), "openai_api_key", type(get_settings().openai_api_key)("sk-test"))
    sent: list[list[dict]] = []

    def fake(messages: list[dict], tools: list[dict]) -> dict:
        sent.append(json.loads(json.dumps(messages)))
        if len(sent) == 1:
            assert {t["function"]["name"] for t in tools} >= {"count_objects", "search_claims", "cctv_face_matches"}
            return {"content": None, "tool_calls": [{"id": "c1", "type": "function",
                                                     "function": {"name": "count_objects", "arguments": json.dumps({"label": "chair", "evidence_code": None})}}]}
        result = json.loads(messages[-1]["content"])
        return {"content": f"Up to {result['videos'][0]['most_visible_at_once']} chairs are visible at once [{result['videos'][0]['source']}]. [S99]"}

    monkeypatch.setattr(assistant, "chat_completion", fake)
    s = _case(client, "ASK-4")
    out = _ask(client, s["case_id"], "How many chairs?")
    assert out["answer"].startswith("Up to 3 chairs") and out["sent_to_ai"] and out["method"].startswith("llm:openai")
    assert [src["ref"] for src in out["sources"]] == ["S1"]  # an invented reference (S99) links to nothing
    text = json.dumps(sent)
    assert "stored_path" not in text and "crop_path" not in text and "jpeg" not in text.lower()
    # The follow-up in the same chat brings the earlier turns, without their old source numbers.
    sent.clear()
    _ask(client, s["case_id"], "And in EV-001?", out["conversation_id"])
    assert [m["role"] for m in sent[0]][:5] == ["system", "system", "user", "assistant", "user"]
    assert sent[0][2]["content"] == "How many chairs?" and "[S" not in sent[0][3]["content"]


def test_viewers_can_ask_and_outsiders_cannot_see_the_case(client: TestClient, rules_only: None) -> None:
    from tests.test_case_access import _investigator

    s = _case(client, "ASK-5")
    assert _member(client, s["case_id"], "AK-V", "viewer").post(f"/api/cases/{s['case_id']}/assistant", json={"question": "How many chairs?"}).status_code == 200
    assert _investigator("AK-O").post(f"/api/cases/{s['case_id']}/assistant", json={"question": "How many chairs?"}).status_code == 404
    assert client.post(f"/api/cases/{s['case_id']}/assistant", json={"question": "  "}).status_code == 422


def test_question_words_map_to_detector_labels() -> None:
    from app.services.assistant import find_label

    assert find_label("How many chairs are there?") == "chair"
    assert find_label("kitne mobile phones hain") == "cell phone"
    assert find_label("When does the bag appear") == "backpack"
    assert find_label("How many people entered") == "person"
    assert find_label("What did Ananya say?") is None


def test_chats_are_saved_like_chatgpt_and_private_to_the_person_who_asked(client: TestClient, rules_only: None) -> None:
    s = _case(client, "ASK-6")
    cid = s["case_id"]
    first = _ask(client, cid, "How many chairs are there?")
    second = _ask(client, cid, "When does a laptop appear?", first["conversation_id"])
    assert second["conversation_id"] == first["conversation_id"]
    other = _ask(client, cid, "How many people?")  # no conversation: a new chat
    assert other["conversation_id"] != first["conversation_id"]

    chats = client.get(f"/api/cases/{cid}/assistant/conversations").json()
    assert [c["title"] for c in chats] == ["How many people?", "How many chairs are there?"]  # newest first
    assert [c["messages"] for c in chats] == [2, 4]
    chat = client.get(f"/api/cases/{cid}/assistant/conversations/{first['conversation_id']}").json()
    assert [(m["role"], m["content"][:20]) for m in chat["items"]] == [
        ("user", "How many chairs are t"[:20]), ("assistant", first["answer"][:20]),
        ("user", "When does a laptop a"), ("assistant", second["answer"][:20])]
    assert chat["items"][1]["sources"] == first["sources"] and chat["items"][1]["method"] == "rules"

    # Another member of the case sees only their own chats, and cannot open, continue or delete this one.
    viewer = _member(client, cid, "AK-P", "viewer")
    assert viewer.get(f"/api/cases/{cid}/assistant/conversations").json() == []
    url = f"/api/cases/{cid}/assistant/conversations/{first['conversation_id']}"
    assert viewer.get(url).status_code == 404 and viewer.delete(url).status_code == 404
    assert viewer.post(f"/api/cases/{cid}/assistant", json={"question": "Hi", "conversation_id": first["conversation_id"]}).status_code == 404
    # Nor through another case's address.
    elsewhere = _case(client, "ASK-7")["case_id"]
    assert client.get(f"/api/cases/{elsewhere}/assistant/conversations/{first['conversation_id']}").status_code == 404

    assert client.delete(url).status_code == 204
    assert client.get(url).status_code == 404
    assert [c["title"] for c in client.get(f"/api/cases/{cid}/assistant/conversations").json()] == ["How many people?"]
    from app.models import AuditLog

    with _session() as db:  # deleting a chat does not delete the record of what was asked
        assert db.query(AuditLog).filter_by(action="assistant.asked", case_id=cid).count() == 3


def _meeting_case(client: TestClient, number: str) -> dict:
    """Samriddh's and Ananaya's faces on tracks 1 and 2, which meet at 4-6 s; tracks 4 and 5 meet at 40 s, faces unknown."""
    import numpy as np

    from app.db.base import utcnow
    from app.models import PersonFaceReference, VideoAppearance, VideoFace, VideoJob

    def unit(*v: float) -> np.ndarray:
        x = np.zeros(128, np.float32)
        x[: len(v)] = v
        return x / np.linalg.norm(x)

    case = client.post("/api/cases", json={
        "case_number": number, "title": "Laptop missing", "category": "Theft", "incident_date": "2026-12-22",
        "persons": [{"name": "Samriddh", "role": "person_of_interest"}, {"name": "Ananaya", "role": "witness"}],
    }).json()
    people = {p["name"]: p["id"] for p in case["persons"]}
    video = client.post(f"/api/cases/{case['id']}/evidence", data={"category": "video"},
                        files={"file": ("audi.mp4", MP4 + number.encode(), "video/mp4")}).json()
    job = client.post(f"/api/video/videos/{video['id']}/analyse").json()
    _finish(job["id"], [(1, "person", 4.0, 6.0, 0.9), (2, "person", 4.0, 6.0, 0.9), (3, "person", 20.0, 30.0, 0.9),
                        (4, "person", 40.0, 42.0, 0.8), (5, "person", 40.0, 42.0, 0.8)])
    with _session() as db:
        tracks = {a.track_id: a for a in db.query(VideoAppearance).filter_by(job_id=job["id"])}
        faces = VideoJob(case_id=case["id"], evidence_item_id=video["id"], kind="faces", status="completed", stage="completed",
                         source_sha256=video["sha256"], settings={}, params={"analysis_job_id": job["id"]}, stats={})
        db.add(faces)
        db.flush()
        for track, vec in ((1, unit(1, 0.2)), (2, unit(0, 1, 0.2))):
            db.add(VideoFace(job_id=faces.id, appearance_id=tracks[track].id, frame_number=100, seconds=4.0, box=[0, 0, 40, 40], width_px=40,
                             detector_score=0.9, frontal=0.9, sharpness=100, quality=0.8, model="sface_2021dec", vector=vec.tobytes(), crop_path=None))
        for name, vec in (("Samriddh", unit(1, 0.1)), ("Ananaya", unit(0, 1, 0.1))):
            db.add(PersonFaceReference(case_id=case["id"], person_id=people[name], photo_sha256="x" * 64, status="ready", vector=vec.tobytes(),
                                       model="sface_2021dec", face_width_px=42, faces_in_photo=1, processed_at=utcnow()))
        db.commit()
        return {"case_id": case["id"], "video": video, "tracks": {t: a.id for t, a in tracks.items()}}


def test_a_collision_question_gets_the_cctv_moment_with_both_people_outlined(client: TestClient, rules_only: None) -> None:
    s = _meeting_case(client, "ASK-M1")
    out = _ask(client, s["case_id"], "When did Samriidh collide with Ananya?")  # misspelt, as people type
    first = out["answer"].splitlines()[1]
    assert first.startswith("• EV-001 at 0:04") and "face similar to Samriddh" in first and "face similar to Ananaya" in first
    assert "possible match" in first and "not identified" not in first
    src = out["sources"][0]
    assert {src["appearance_id"], src["other_appearance_id"]} == {s["tracks"][1], s["tracks"][2]} and src["seconds"] == 4.0
    # The unknown pair is still listed, after the people asked about, and never named.
    assert "0:40" in out["answer"] and "person 4 (not identified)" in out["answer"]
    assert "0:20" not in out["answer"]  # someone alone is no meeting
    assert "Watch each moment" in out["answer"]


def test_meetings_are_found_without_a_recording_start_and_ranked_by_the_people_asked_about(client: TestClient) -> None:
    from app.models import User
    from app.services.assistant import Context, tool_people_meeting

    s = _meeting_case(client, "ASK-M2")
    with _session() as db:
        from app.models import Case

        ctx = Context(db=db, user=db.query(User).first(), case=db.get(Case, s["case_id"]))
        r = tool_people_meeting(ctx, "Samrit", "Ananya")
        assert r["people_asked_about"] == ["Samriddh", "Ananaya"]
        best = r["events"][0]
        assert best["matches_the_people_asked_about"] == "both" and best["closest_at_video_time"] == "0:04"
        assert best["recorded_time"] is None and best["video_time"] == "0:04–0:06"  # the video time is known without a recording start
        assert [e["matches_the_people_asked_about"] for e in r["events"]] == ["both", "none"]
        assert "one person standing behind" not in r["how_found"] and "one behind the other" in r["how_found"]
        db.rollback()
