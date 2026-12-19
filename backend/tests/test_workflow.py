"""API integration tests: the complete statement-to-report workflow against PostgreSQL."""

from pathlib import Path

from fastapi.testclient import TestClient

SAMPLE = Path(__file__).resolve().parents[2] / "sample_data"
STATEMENT = (
    "I reached home at approximately 11:00 PM. I switched off my phone at 11:15 PM. "
    "I did not contact Vikram after reaching home."
)


def _create_case(client: TestClient) -> dict:
    r = client.post(
        "/api/cases",
        json={
            "case_number": "TEST-001",
            "title": "Workflow test case",
            "category": "Other",
            "incident_date": "2026-03-14",
            "timezone": "Asia/Kolkata",
            "persons": [
                {"name": "Arjun", "role": "subject", "phone_numbers": ["+91-90000-00001"], "device_ids": ["DEV-ARJ-01"]},
                {"name": "Vikram", "role": "complainant", "phone_numbers": ["+91-90000-00002"]},
            ],
        },
    )
    assert r.status_code == 201, r.text
    return r.json()


def test_requires_authentication(db_ready: None) -> None:
    from app.main import app

    assert TestClient(app).get("/api/cases").status_code == 401


def test_full_workflow(client: TestClient) -> None:
    case = _create_case(client)
    cid = case["id"]
    persons = {p["name"]: p for p in case["persons"]}
    r = client.post(
        f"/api/cases/{cid}/locations",
        json={"name": "Arjun's residence", "kind": "residence", "latitude": 12.9345, "longitude": 77.6244,
              "radius_m": 150, "associated_person_id": persons["Arjun"]["id"], "wifi_ssids": ["Arjun-Home-5G"]},
    )
    assert r.status_code == 201

    # statement (direct text) + extraction via the labelled fallback
    r = client.post(f"/api/cases/{cid}/statements",
                    data={"title": "Statement of Arjun", "person_id": persons["Arjun"]["id"], "text": STATEMENT})
    assert r.status_code == 201, r.text
    sid = r.json()["id"]
    r = client.post(f"/api/statements/{sid}/extract-claims")
    assert r.status_code == 200, r.text
    extraction = r.json()
    assert extraction["method"] == "demo_fallback"
    assert extraction["claims_created"] == 3
    assert any("No LLM API key" in w for w in extraction["warnings"])
    claims = extraction["claims"]
    assert all(STATEMENT[c["char_start"]:c["char_end"]] == c["original_sentence"] for c in claims)

    # evidence upload + parsing, original preserved and hashed
    for rel, category in [("calls/arjun_cdr.csv", "call"), ("gps/arjun_device_locations.csv", "gps"),
                          ("device/arjun_device_activity.csv", "device"), ("cctv/residence_gate_camera.json", "cctv")]:
        path = SAMPLE / rel
        with path.open("rb") as fh:
            r = client.post(f"/api/cases/{cid}/evidence", data={"category": category},
                            files={"file": (path.name, fh, "text/plain")})
        assert r.status_code == 201, r.text
        assert r.json()["processing_status"] == "processed"
        assert len(r.json()["sha256"]) == 64
    item = r.json()
    raw = client.get(f"/api/evidence/{item['id']}/file")
    assert raw.content == (SAMPLE / "cctv/residence_gate_camera.json").read_bytes()

    # correlation
    r = client.post(f"/api/cases/{cid}/analysis/run", json={})
    assert r.status_code == 200, r.text
    findings = {f["claim"]["event_type"]: f for f in r.json()["findings"]}
    assert findings["arrival"]["status"] == "consistent"
    assert findings["device_off"]["status"] == "consistent"
    contradiction = findings["no_communication"]
    assert contradiction["status"] == "potential_contradiction"
    primary = [e for e in contradiction["evidence"] if e["role"] == "primary"]
    assert primary and primary[0]["record"]["phone_to"] == "+91-90000-00002"
    assert contradiction["limitations"], "every finding must state limitations"
    text = (contradiction["title"] + contradiction["explanation"]).lower()
    assert "guilty" not in text and "lied" not in text and "false statement" not in text

    # investigator review is recorded
    r = client.post(f"/api/findings/{contradiction['id']}/review", json={"action": "needs_more_evidence", "note": "Verify with operator"})
    assert r.status_code == 200
    assert r.json()["review_status"] == "needs_more_evidence"
    assert r.json()["review_actions"][-1]["note"] == "Verify with operator"

    # re-running keeps the review decision
    r = client.post(f"/api/cases/{cid}/analysis/run", json={})
    again = next(f for f in r.json()["findings"] if f["claim"]["event_type"] == "no_communication")
    assert again["review_status"] == "needs_more_evidence"

    # timeline, network, report, audit
    tl = client.get(f"/api/cases/{cid}/timeline").json()
    assert any(e["kind"] == "claim" and e["time_inferred"] for e in tl["events"])
    net = client.get(f"/api/cases/{cid}/network").json()
    assert {"investigator_confirmed", "recorded", "system_derived"} <= {e["basis"] for e in net["edges"]}
    # Every link on the Evidence Map is a real finding, record and claim of this case, and says why it is there.
    ids = {n["id"] for n in net["nodes"]}
    assert net["analysed"] is True and all(e["basis_detail"] and {e["source"], e["target"]} <= ids for e in net["edges"])
    latest = {f["id"]: f for f in client.get(f"/api/cases/{cid}/analysis").json()["findings"]}
    real = {(f"claim:{f['claim_id']}", f"record:{e['record']['id']}") for f in latest.values() for e in f["evidence"]}
    drawn = [e for e in net["edges"] if e["target"].startswith("record:")]
    assert drawn and {(e["source"], e["target"]) for e in drawn} == real
    assert all(latest[e["data"]["finding_id"]]["review_status"] == e["data"]["review_status"] for e in drawn)
    claim = next(n for n in net["nodes"] if n["id"] == f"claim:{contradiction['claim_id']}")
    assert claim["data"]["original_sentence"] in STATEMENT
    assert claim["data"]["finding_status"] == "potential_contradiction"
    assert claim["data"]["finding_review_status"] == "needs_more_evidence"
    r = client.post(f"/api/cases/{cid}/reports")
    assert r.status_code == 201
    pdf = client.get(f"/api/reports/{r.json()['id']}/download")
    assert pdf.status_code == 200 and pdf.content.startswith(b"%PDF")
    actions = {a["action"] for a in client.get("/api/audit", params={"case_id": cid, "limit": 200}).json()["items"]}
    assert {"case.created", "statement.added", "claims.extracted", "evidence.uploaded", "analysis.executed",
            "finding.reviewed", "report.generated"} <= actions


def test_validation_errors(client: TestClient) -> None:
    cid = _create_case(client)["id"]
    assert client.post("/api/cases", json={"case_number": "TEST-001", "title": "Dup", "category": "Other"}).status_code == 409
    r = client.post(f"/api/cases/{cid}/evidence", data={"category": "gps"}, files={"file": ("x.exe", b"MZ", "application/octet-stream")})
    assert r.status_code == 422
    r = client.post(f"/api/cases/{cid}/statements", data={"title": "Empty"})
    assert r.status_code == 422
    # A whole statement pasted into the title must give a clear 422, not a database 500.
    r = client.post(f"/api/cases/{cid}/statements", data={"title": "x" * 3000, "text": "I reached home at 11 PM."})
    assert r.status_code == 422
    assert "too long" in r.json()["detail"]
    r = client.post(f"/api/cases/{cid}/evidence", data={"category": "gps", "title": "x" * 300},
                    files={"file": ("g.csv", b"timestamp,lat,lon\n", "text/csv")})
    assert r.status_code == 422
    r = client.post(f"/api/cases/{cid}/analysis/run", json={})
    assert r.status_code == 422  # no claims yet


def test_audio_statement_without_stt_is_not_faked(client: TestClient) -> None:
    cid = _create_case(client)["id"]
    r = client.post(f"/api/cases/{cid}/statements", data={"title": "Recorded interview"},
                    files={"file": ("interview.mp3", b"ID3fake-audio-bytes", "audio/mpeg")})
    assert r.status_code == 201
    body = r.json()
    assert body["transcription_status"] == "unavailable"
    assert body["text"] == ""
    # manual transcript can then be entered
    r = client.patch(f"/api/statements/{body['id']}", json={"text": "I reached home at 11 PM."})
    assert r.json()["text_status"] == "manual"
