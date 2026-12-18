"""The case timeline: real events only, in time order, updated by new evidence."""

import pytest
from fastapi.testclient import TestClient

from app.models import Claim, EvidenceRecord
from app.services.timeline import claim_title, record_title


def _upload(client: TestClient, case_id: str, category: str, csv: str) -> None:
    r = client.post(f"/api/cases/{case_id}/evidence", data={"category": category}, files={"file": (f"{category}.csv", csv.encode(), "text/csv")})
    assert r.status_code == 201, r.text


def test_new_statements_and_evidence_appear_in_time_order(client: TestClient) -> None:
    case_id = client.post(
        "/api/cases", json={"case_number": "TL-001", "title": "Timeline case", "category": "Theft", "incident_date": "2026-03-14"}
    ).json()["id"]
    url = f"/api/cases/{case_id}/timeline"
    assert client.get(url).json()["events"] == []

    _upload(client, case_id, "device", "timestamp,device_id,event\n2026-03-14 23:30:00,DEV-1,screen_unlock\n")
    st = client.post(
        f"/api/cases/{case_id}/statements", data={"title": "S", "text": "I reached home at 11:00 PM. He sounded angry."}
    ).json()["id"]
    client.post(f"/api/statements/{st}/extract-claims")
    _upload(client, case_id, "wifi", "timestamp,device_id,ssid,event\n2026-03-14 22:00:00,DEV-1,Home,connected\n")

    data = client.get(url).json()
    starts = [e["start"] for e in data["events"]]
    assert starts == sorted(starts) and all(starts)
    records = [(e["lane"], e["title"]) for e in data["events"] if e["kind"] == "record"]
    assert records == [("wifi", "Wi-Fi connected"), ("device", "Screen unlock")]
    claims = [e for e in data["events"] if e["kind"] == "claim"]
    assert claims[0]["title"] == "Arrival" and not claims[0]["time_inferred"]
    assert claims[0]["date_inferred"]  # only "11:00 PM" was said
    assert all(e["title"] and e["summary"] for e in data["events"])


@pytest.mark.parametrize(
    ("event_type", "polarity", "title"),
    [
        ("arrival", "affirmed", "Arrival"),
        ("arrival", "negated", "Statement by Asha"),
        ("no_communication", "negated", "No communication"),
        ("other", "affirmed", "Statement by Asha"),
    ],
)
def test_claim_titles_never_reverse_the_meaning(event_type: str, polarity: str, title: str) -> None:
    assert claim_title(Claim(event_type=event_type, polarity=polarity, speaker="Asha")) == title


def test_record_titles() -> None:
    assert record_title(EvidenceRecord(record_type="call", direction="outgoing")) == "Outgoing call"
    assert record_title(EvidenceRecord(record_type="sms", direction="incoming")) == "Incoming SMS"
    assert record_title(EvidenceRecord(record_type="sms")) == "SMS"
    assert record_title(EvidenceRecord(record_type="cctv", event="person")) == "CCTV observation"
    assert record_title(EvidenceRecord(record_type="device_event")) == "Device activity"
