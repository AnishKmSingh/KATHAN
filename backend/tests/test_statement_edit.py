"""Correcting a statement's details: title, who gave it, its dates and language."""

from fastapi.testclient import TestClient


def _setup(client: TestClient, number: str) -> tuple[str, dict, dict]:
    r = client.post(
        "/api/cases",
        json={
            "case_number": number,
            "title": "Edit case",
            "category": "Theft",
            "incident_date": "2026-03-14",
            "persons": [{"name": "Meera", "role": "victim"}, {"name": "Ravi", "role": "witness"}],
        },
    )
    assert r.status_code == 201, r.text
    case = r.json()
    people = {p["name"]: p["id"] for p in case["persons"]}
    st = client.post(
        f"/api/cases/{case['id']}/statements",
        data={"title": "Statement of Meera", "person_id": people["Meera"], "text": "I reached home at 11 PM.", "reference_date": "2026-03-14"},
    ).json()
    return case["id"], people, st


def _last_update(client: TestClient, case_id: str) -> dict:
    items = client.get("/api/audit", params={"case_id": case_id, "limit": 50}).json()["items"]
    return next(e for e in items if e["action"] == "statement.updated")


def test_dates_person_and_title_can_be_corrected_and_are_audited(client: TestClient) -> None:
    case_id, people, st = _setup(client, "SE-001")
    body = {
        "title": "Statement of Ravi",
        "person_id": people["Ravi"],
        "reference_date": "2026-03-13",
        "statement_date": "2026-03-15T06:00:00Z",
        "language": "hi",
    }
    r = client.patch(f"/api/statements/{st['id']}", json=body)
    assert r.status_code == 200, r.text
    out = r.json()
    assert out["title"] == "Statement of Ravi" and out["person_name"] == "Ravi"
    assert out["reference_date"] == "2026-03-13" and out["statement_date"].startswith("2026-03-15T06:00")
    assert out["language"] == "hi" and out["text"] == "I reached home at 11 PM."

    changes = _last_update(client, case_id)["details"]["changes"]
    assert changes["reference_date"] == {"before": "2026-03-14", "after": "2026-03-13"}
    assert changes["person_id"] == {"before": "Meera", "after": "Ravi"}
    assert changes["statement_date"]["before"] is None


def test_dates_can_be_cleared(client: TestClient) -> None:
    _, _, st = _setup(client, "SE-002")
    r = client.patch(f"/api/statements/{st['id']}", json={"reference_date": None, "person_id": None})
    assert r.status_code == 200
    assert r.json()["reference_date"] is None and r.json()["person_name"] is None


def test_impossible_dates_are_refused(client: TestClient) -> None:
    _, _, st = _setup(client, "SE-003")
    url = f"/api/statements/{st['id']}"
    assert client.patch(url, json={"reference_date": "2999-01-01"}).status_code == 422
    assert client.patch(url, json={"statement_date": "2999-01-01T00:00:00Z"}).status_code == 422
    # Events after the statement was recorded.
    r = client.patch(url, json={"statement_date": "2026-03-10T10:00:00Z", "reference_date": "2026-03-14"})
    assert r.status_code == 422 and "after the date the statement was recorded" in r.json()["detail"]
    assert client.get(url).json()["reference_date"] == "2026-03-14"


def test_blank_title_and_unknown_person_are_refused(client: TestClient) -> None:
    _, _, st = _setup(client, "SE-004")
    url = f"/api/statements/{st['id']}"
    assert client.patch(url, json={"title": "   "}).status_code == 422
    assert client.patch(url, json={"person_id": "not-a-person"}).status_code in (404, 422)


def test_saving_without_changes_records_no_differences(client: TestClient) -> None:
    case_id, people, st = _setup(client, "SE-005")
    client.patch(f"/api/statements/{st['id']}", json={"title": "Statement of Meera", "person_id": people["Meera"], "reference_date": "2026-03-14"})
    assert _last_update(client, case_id)["details"] == {}
