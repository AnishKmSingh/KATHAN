"""Evidence gaps (stage 2): investigator review, manual gaps, AI follow-up tasks, assignment.

The LLM is replaced by a fake that returns fixed JSON, so no network call is made.
"""

from datetime import date, timedelta

import pytest
from fastapi.testclient import TestClient

from app.core.errors import ServiceUnavailable

from .test_case_access import _investigator, _share
from .test_gaps import FakeProvider, _case, _gap, _use


def _task(title: str, claims: list[str] | None = None, steps: list[str] | None = None) -> dict:
    return {"title": title, "description": "why", "steps": ["Send a lawful request", "Upload the extract"] if steps is None else steps,
            "evidence_to_collect": "Operator extract", "related_claim_refs": claims or []}


class TaskFake(FakeProvider):
    def __init__(self, gaps: list[dict], tasks: list[dict], fail_tasks: bool = False) -> None:
        super().__init__(gaps)
        self.tasks = tasks
        self.fail_tasks = fail_tasks

    def generate_json(self, prompt: str, schema: dict, name: str) -> dict:
        if name == "follow_up_tasks":
            self.prompts[name] = prompt
            self.calls.append(name)
            if self.fail_tasks:
                raise ServiceUnavailable("Gemini API error 503: overloaded (gave up after 3 attempts)")
            return {"tasks": self.tasks}
        return super().generate_json(prompt, schema, name)


def _setup(client: TestClient, monkeypatch: pytest.MonkeyPatch, tasks: list[dict]) -> tuple[str, dict, str, TaskFake]:
    """A case with one AI-suggested gap; returns case id, the gap, a claim code and the fake."""
    cid = _case(client)
    code = next(c["claim_code"] for c in client.get(f"/api/cases/{cid}/claims").json() if c["event_type"] == "no_communication")
    fake = TaskFake([_gap("No call records for Arjun's second phone", claim_refs=[code], evidence_refs=["EV-001"])], tasks)
    _use(monkeypatch, fake)
    data = client.post(f"/api/cases/{cid}/gaps/analyze").json()
    return cid, data["gaps"][0], code, fake


def _gap_of(data: dict, gap_id: str) -> dict:
    return next(g for g in data["gaps"] if g["id"] == gap_id)


def test_approval_generates_tasks_and_nothing_is_approved_automatically(client: TestClient, monkeypatch: pytest.MonkeyPatch) -> None:
    tasks = [
        _task("Obtain operator call records for the second phone", claims=["CL-001"]),
        _task("Obtain operator call records for second phone"),  # repeats the first
        _task("Interview the hostel warden", claims=["CL-999"]),  # unknown claim
        _task("Request the SIM registration details", steps=[]),  # no steps
        _task("Request cell-site data for the night"),
    ]
    cid, gap, code, fake = _setup(client, monkeypatch, tasks)
    assert gap["status"] == "ai_suggested" and gap["tasks"] == []
    assert "follow_up_tasks" not in fake.calls  # no tasks before an investigator approves

    data = client.post(f"/api/gaps/{gap['id']}/review", json={"action": "approve", "note": "Relevant"}).json()
    g = _gap_of(data, gap["id"])
    assert g["status"] == "open" and g["task_generation_status"] == "completed"
    assert [t["title"] for t in g["tasks"]] == ["Obtain operator call records for the second phone", "Request cell-site data for the night"]
    assert all(t["status"] == "ai_suggested" for t in g["tasks"])  # suggestions wait for review
    assert g["tasks"][0]["claims"][0]["claim_code"] == "CL-001" and g["tasks"][0]["task_code"] == "TASK-001"
    notes = " ".join(g["task_generation_notes"])
    assert "repeats the task" in notes and "CL-999" in notes and "no steps" in notes
    assert data["counts"]["tasks_awaiting_review"] == 2
    prompt = fake.prompts["follow_up_tasks"]
    assert "A missing record is not proof" in prompt and "Never conclude guilt" in prompt and gap["gap_code"] in prompt

    # asking again does not repeat existing tasks
    fake.tasks = [_task("Obtain operator call records for the second phone"), _task("Request cell site data for that night")]
    data = client.post(f"/api/gaps/{gap['id']}/tasks/generate").json()
    g = _gap_of(data, gap["id"])
    assert len(g["tasks"]) == 2 and sum("repeats the task" in n for n in g["task_generation_notes"]) == 2
    assert "TASK-001 (gap GAP-001, ai_suggested)" in fake.prompts["follow_up_tasks"]

    actions = [e["action"] for e in g["events"]]
    assert actions[:2] == ["suggested", "approved"] and actions.count("suggested") == 3 and "tasks_none" in actions


def test_gap_review_rules_and_history(client: TestClient, monkeypatch: pytest.MonkeyPatch) -> None:
    cid, gap, _code, fake = _setup(client, monkeypatch, [_task("Obtain operator call records")])
    gid = gap["id"]
    r = client.post(f"/api/gaps/{gid}/review", json={"action": "reject"})
    assert r.status_code == 422 and "reason" in r.json()["detail"]

    # editing keeps it a suggestion and records old and new values
    data = client.patch(f"/api/gaps/{gid}", json={"title": "Call records for the second phone", "priority": "medium"}).json()
    g = _gap_of(data, gid)
    assert g["status"] == "ai_suggested" and g["priority"] == "medium"
    edit = g["events"][-1]
    assert edit["action"] == "edited" and edit["details"]["changes"]["title"]["from"] == "No call records for Arjun's second phone"

    data = client.post(f"/api/gaps/{gid}/review", json={"action": "approve"}).json()
    task = _gap_of(data, gid)["tasks"][0]
    assert client.post(f"/api/gaps/{gid}/review", json={"action": "approve"}).status_code == 409

    # a gap with an approved task cannot be rejected
    client.post(f"/api/tasks/{task['id']}/review", json={"action": "approve"})
    r = client.post(f"/api/gaps/{gid}/review", json={"action": "reject", "note": "Not needed"})
    assert r.status_code == 409 and task["task_code"] in r.json()["detail"]
    client.post(f"/api/tasks/{task['id']}/review", json={"action": "reject", "note": "Duplicate of another enquiry"})
    data = client.post(f"/api/gaps/{gid}/review", json={"action": "reject", "note": "Not needed"}).json()
    g = _gap_of(data, gid)
    assert g["status"] == "rejected"
    assert client.patch(f"/api/gaps/{gid}", json={"title": "Changed again"}).status_code == 409

    # restoring an AI gap makes it a suggestion again; earlier history stays
    data = client.post(f"/api/gaps/{gid}/review", json={"action": "restore"}).json()
    g = _gap_of(data, gid)
    assert g["status"] == "ai_suggested"
    assert [e["action"] for e in g["events"]][:3] == ["suggested", "edited", "approved"] and g["events"][-1]["action"] == "restored"

    audit = {e["action"] for e in client.get("/api/audit", params={"case_id": cid, "limit": 500}).json()["items"]}
    assert {"gap.edited", "gap.approved", "gap.rejected", "gap.restored", "task.approved", "task.rejected", "task.suggested"} <= audit


def test_manual_gap(client: TestClient, monkeypatch: pytest.MonkeyPatch) -> None:
    cid, gap, code, fake = _setup(client, monkeypatch, [_task("Collect the Gate 1 register for 14 March")])
    claim_id = next(c["id"] for c in client.get(f"/api/cases/{cid}/claims").json() if c["claim_code"] == code)
    body = {"title": "Gate 1 visitor register for 14 March", "description": "Not uploaded", "reason": "Arrival time unverified",
            "priority": "high", "suggested_evidence": "Register pages", "claim_ids": [claim_id]}

    assert client.post(f"/api/cases/{cid}/gaps", json={**body, "claim_ids": ["nope"]}).status_code == 422
    r = client.post(f"/api/cases/{cid}/gaps", json=body)
    assert r.status_code == 201, r.text
    g = next(x for x in r.json()["gaps"] if x["source"] == "manual")
    assert g["status"] == "open" and g["gap_code"] == "GAP-002" and g["claims"][0]["id"] == claim_id
    assert [t["status"] for t in g["tasks"]] == ["ai_suggested"]  # tasks generated by the AI, still to review
    assert g["events"][0]["summary"].startswith("GAP-002 added manually by")

    r = client.post(f"/api/cases/{cid}/gaps", json={**body, "title": "Gate-1 visitor register for 14 March."})
    assert r.status_code == 409 and "GAP-002" in r.json()["detail"]

    # without the AI the gap is still created; the failure is saved and can be retried
    fake.fail_tasks = True
    r = client.post(f"/api/cases/{cid}/gaps", json={**body, "title": "Hostel CCTV for the back entrance"})
    g = next(x for x in r.json()["gaps"] if x["title"] == "Hostel CCTV for the back entrance")
    assert r.status_code == 201 and g["status"] == "open" and g["tasks"] == []
    assert g["task_generation_status"] == "failed" and "overloaded" in g["task_generation_error"]
    assert client.post(f"/api/gaps/{g['id']}/tasks/generate").status_code == 503
    fake.fail_tasks = False
    fake.tasks = [_task("Request back-entrance CCTV from the hostel")]
    g = _gap_of(client.post(f"/api/gaps/{g['id']}/tasks/generate").json(), g["id"])
    assert g["task_generation_status"] == "completed" and g["task_generation_error"] is None and len(g["tasks"]) == 1

    # restoring a rejected manual gap makes it open again
    client.post(f"/api/tasks/{g['tasks'][0]['id']}/review", json={"action": "reject", "note": "x"})
    client.post(f"/api/gaps/{g['id']}/review", json={"action": "reject", "note": "Covered elsewhere"})
    g = _gap_of(client.post(f"/api/gaps/{g['id']}/review", json={"action": "restore"}).json(), g["id"])
    assert g["status"] == "open"


def test_assignment_due_date_and_status(client: TestClient, monkeypatch: pytest.MonkeyPatch) -> None:
    cid, gap, _code, _fake = _setup(client, monkeypatch, [_task("Obtain operator call records")])
    data = client.post(f"/api/gaps/{gap['id']}/review", json={"action": "approve"}).json()
    tid = _gap_of(data, gap["id"])["tasks"][0]["id"]
    analyst = _investigator("ANA-9")
    _share(client, cid, "ANA-9", "analyst")
    _investigator("VIEW-9")
    _share(client, cid, "VIEW-9", "viewer")
    _investigator("OUT-9")

    assignees = {a["name"]: a["role"] for a in client.get(f"/api/cases/{cid}/gaps").json()["assignees"]}
    assert assignees == {"Test Investigator": "owner", "Investigator ANA-9": "analyst"}
    ids = {u["full_name"]: u["id"] for u in _users()}

    r = client.patch(f"/api/tasks/{tid}", json={"assigned_to_id": ids["Investigator ANA-9"]})
    assert r.status_code == 409  # approve first
    client.post(f"/api/tasks/{tid}/review", json={"action": "approve"})
    for who in ("Investigator VIEW-9", "Investigator OUT-9"):
        assert client.patch(f"/api/tasks/{tid}", json={"assigned_to_id": ids[who]}).status_code == 403
    r = client.patch(f"/api/tasks/{tid}", json={"due_date": (date.today() - timedelta(days=2)).isoformat()})
    assert r.status_code == 422
    due = (date.today() + timedelta(days=4)).isoformat()
    data = client.patch(f"/api/tasks/{tid}", json={"assigned_to_id": ids["Investigator ANA-9"], "due_date": due}).json()
    t = data["tasks"][0]
    assert t["assigned_to_name"] == "Investigator ANA-9" and t["due_date"] == due

    # the assigned analyst works on it; done never resolves the gap
    assert analyst.patch(f"/api/tasks/{tid}", json={"status": "in_progress"}).status_code == 200
    data = analyst.patch(f"/api/tasks/{tid}", json={"status": "done"}).json()
    g = _gap_of(data, gap["id"])
    assert g["tasks"][0]["status"] == "done" and g["status"] == "open"
    summaries = [e["summary"] for e in g["events"] if e["action"] == "updated"]
    assert any("assigned to Investigator ANA-9" in s for s in summaries) and any("status done" in s for s in summaries)
    assert client.patch(f"/api/tasks/{tid}", json={"status": "resolved"}).status_code == 422

    # a viewer can read but not change
    viewer = _investigator("VIEW-8")
    _share(client, cid, "VIEW-8", "viewer")
    assert viewer.get(f"/api/cases/{cid}/gaps").status_code == 200
    assert viewer.patch(f"/api/tasks/{tid}", json={"status": "approved"}).status_code == 403
    assert viewer.post(f"/api/gaps/{gap['id']}/review", json={"action": "reject", "note": "x"}).status_code == 403


def _users() -> list[dict]:
    from sqlalchemy import select

    from app.db.session import get_sessionmaker
    from app.models import User

    with get_sessionmaker()() as db:
        return [{"id": u.id, "full_name": u.full_name} for u in db.scalars(select(User))]
