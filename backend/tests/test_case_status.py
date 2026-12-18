"""Case status: only an investigator changes it, solved needs confirming, every change is audited."""

from pathlib import Path

from fastapi.testclient import TestClient

SAMPLE = Path(__file__).resolve().parents[2] / "sample_data"


def _case(client: TestClient, number: str) -> str:
    r = client.post("/api/cases", json={"case_number": number, "title": "Status case", "category": "Theft"})
    assert r.status_code == 201, r.text
    return r.json()["id"]


def _status(client: TestClient, case_id: str, **body: object):  # noqa: ANN202
    return client.post(f"/api/cases/{case_id}/status", json=body)


def _audit(client: TestClient, case_id: str, action: str) -> list[dict]:
    items = client.get("/api/audit", params={"case_id": case_id, "limit": 100}).json()["items"]
    return [e for e in items if e["action"] == action]


def test_a_new_case_is_active_and_not_urgent(client: TestClient) -> None:
    c = client.get(f"/api/cases/{_case(client, 'ST-001')}").json()
    assert c["status"] == "active" and c["is_urgent"] is False
    assert c["solved_at"] is None and c["status_changed_at"] is None


def test_solved_needs_explicit_confirmation(client: TestClient) -> None:
    case_id = _case(client, "ST-002")
    r = _status(client, case_id, status="solved")
    assert r.status_code == 422 and "Confirm" in r.json()["detail"]
    assert client.get(f"/api/cases/{case_id}").json()["status"] == "active"

    r = _status(client, case_id, status="solved", confirm_solved=True, note="Charge sheet filed")
    assert r.status_code == 200
    body = r.json()
    assert body["status"] == "solved" and body["solved_at"] and body["status_changed_at"]
    assert body["status_changed_by_name"] == "Test Investigator"
    entry = _audit(client, case_id, "case.status_changed")[0]
    assert entry["details"] == {"before": "active", "after": "solved", "note": "Charge sheet filed"}
    assert "from Active to Solved" in entry["summary"]


def test_every_status_change_is_audited_and_reopening_clears_the_closure_date(client: TestClient) -> None:
    case_id = _case(client, "ST-003")
    for status in ("under_review", "active", "under_review"):
        assert _status(client, case_id, status=status).status_code == 200
    assert _status(client, case_id, status="solved", confirm_solved=True).json()["solved_at"]
    reopened = _status(client, case_id, status="active").json()
    assert reopened["solved_at"] is None
    changes = [e["details"]["after"] for e in reversed(_audit(client, case_id, "case.status_changed"))]
    assert changes == ["under_review", "active", "under_review", "solved", "active"]
    # Setting the same status again changes nothing and adds no audit entry.
    assert _status(client, case_id, status="active").status_code == 200
    assert len(_audit(client, case_id, "case.status_changed")) == 5


def test_unknown_or_old_statuses_are_refused(client: TestClient) -> None:
    case_id = _case(client, "ST-004")
    assert _status(client, case_id, status="closed").status_code == 422
    assert _status(client, case_id, status="urgent").status_code == 422
    assert _status(client, case_id, status="on_hold").status_code == 422
    assert _status(client, case_id, status="archived").status_code == 422  # only through Archive case
    # The ordinary edit endpoint cannot change the status.
    client.patch(f"/api/cases/{case_id}", json={"status": "solved"})
    assert client.get(f"/api/cases/{case_id}").json()["status"] == "active"


def test_urgent_is_only_set_by_hand_and_is_audited(client: TestClient) -> None:
    case_id = _case(client, "ST-005")
    r = client.post(f"/api/cases/{case_id}/urgent", json={"is_urgent": True})
    assert r.status_code == 200 and r.json()["is_urgent"] is True
    assert client.post(f"/api/cases/{case_id}/urgent", json={"is_urgent": False}).json()["is_urgent"] is False
    assert [e["details"]["is_urgent"] for e in _audit(client, case_id, "case.urgency_changed")] == [False, True]


def test_the_cases_list_filters_by_status(client: TestClient) -> None:
    reviewed = _case(client, "ST-006")
    _status(client, reviewed, status="under_review")
    numbers = lambda s: {c["case_number"] for c in client.get("/api/cases", params={"status": s}).json()}  # noqa: E731
    assert "ST-006" in numbers("under_review")
    assert "ST-006" not in numbers("active")


def test_running_the_analysis_never_changes_the_status(client: TestClient) -> None:
    case_id = _case(client, "ST-007")
    st = client.post(
        f"/api/cases/{case_id}/statements",
        data={"title": "Statement", "text": "I reached home at 11:00 PM on 14 March 2026."},
    ).json()
    client.post(f"/api/statements/{st['id']}/extract-claims", params={"use_fallback": True})
    with (SAMPLE / "gps" / "arjun_device_locations.csv").open("rb") as fh:
        client.post(f"/api/cases/{case_id}/evidence", data={"category": "gps"}, files={"file": ("gps.csv", fh, "text/csv")})
    assert client.post(f"/api/cases/{case_id}/analysis/run", json={}).status_code < 300
    c = client.get(f"/api/cases/{case_id}").json()
    assert c["status"] == "active" and c["solved_at"] is None
    assert _audit(client, case_id, "case.status_changed") == []


def test_dashboard_reports_real_status_and_evidence_counts(client: TestClient) -> None:
    case_id = _case(client, "ST-008")
    with (SAMPLE / "gps" / "arjun_device_locations.csv").open("rb") as fh:
        client.post(f"/api/cases/{case_id}/evidence", data={"category": "gps"}, files={"file": ("gps.csv", fh, "text/csv")})
    client.post(f"/api/cases/{case_id}/urgent", json={"is_urgent": True})
    before = client.get("/api/dashboard").json()
    assert before["open_cases"][0]["id"] == case_id  # urgent cases come first
    assert before["evidence_distribution"]["gps"] >= 1
    assert sum(before["case_status"].values()) == before["metrics"]["total_cases"]
    assert {"case.created", "evidence.uploaded", "case.urgency_changed"} <= {e["action"] for e in before["recent_activity"]}
    assert all(e["action"].split(".")[0] != "user" for e in before["recent_activity"])

    _status(client, case_id, status="solved", confirm_solved=True)
    after = client.get("/api/dashboard").json()
    assert after["case_status"]["solved"] == before["case_status"]["solved"] + 1
    assert case_id not in {c["id"] for c in after["open_cases"]}
