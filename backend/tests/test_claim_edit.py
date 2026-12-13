"""Editing a claim must not change what the UI says was stated or inferred, unless the investigator changed it."""

from fastapi.testclient import TestClient


def _claims(client: TestClient) -> tuple[str, list[dict]]:
    case = client.post(
        "/api/cases",
        json={
            "case_number": "EDIT-1", "title": "Edit case", "category": "Other", "incident_date": "2026-03-14",
            "persons": [{"name": "Arjun", "role": "subject"}, {"name": "Vikram", "role": "complainant"}],
        },
    ).json()
    st = client.post(
        f"/api/cases/{case['id']}/statements",
        data={
            "title": "S", "person_id": case["persons"][0]["id"],
            "text": "I reached home at approximately 11:00 PM. I did not contact Vikram after reaching home.",
        },
    ).json()
    return case["id"], client.post(f"/api/statements/{st['id']}/extract-claims").json()["claims"]


def test_editing_another_field_keeps_the_inferred_time_label(client: TestClient) -> None:
    _, claims = _claims(client)
    claim = next(c for c in claims if "time_start" in c["inferred_fields"])
    # The edit form always sends the time, even when only the subject was changed.
    r = client.patch(f"/api/claims/{claim['id']}", json={"subject": "Vikram", "time_start": claim["time_start"]})
    assert r.status_code == 200
    assert r.json()["subject"] == "Vikram"
    assert "time_start" in r.json()["inferred_fields"]
    r = client.patch(f"/api/claims/{claim['id']}", json={"time_start": "2026-03-14T17:45:00Z"})
    assert "time_start" not in r.json()["inferred_fields"]


def test_claim_date_uses_the_case_timezone(client: TestClient) -> None:
    _, claims = _claims(client)
    r = client.patch(f"/api/claims/{claims[0]['id']}", json={"time_start": "2026-03-14T18:37:00Z"})  # 00:07 on the 15th in India
    assert r.json()["claim_date"] == "2026-03-15"
