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


def _ask(c: TestClient, case_id: str, question: str, history: list | None = None) -> dict:
    r = c.post(f"/api/cases/{case_id}/assistant", json={"question": question, "history": history or []})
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
    out = _ask(client, s["case_id"], "How many chairs?", [{"role": "user", "content": "Hi"}, {"role": "assistant", "content": "Hello"}])
    assert out["answer"].startswith("Up to 3 chairs") and out["sent_to_ai"] and out["method"].startswith("llm:openai")
    assert [src["ref"] for src in out["sources"]] == ["S1"]  # an invented reference (S99) links to nothing
    text = json.dumps(sent)
    assert "stored_path" not in text and "crop_path" not in text and "jpeg" not in text.lower()
    assert [m["role"] for m in sent[0]][:4] == ["system", "system", "user", "assistant"]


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
