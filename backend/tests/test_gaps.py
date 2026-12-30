"""AI evidence gaps (stage 1): policy requirements, validated gap generation, duplicates, failures.

The LLM is replaced by a fake that returns fixed JSON, so no network call is made.
"""

from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from app.core.errors import ServiceUnavailable

SAMPLE = Path(__file__).resolve().parents[2] / "sample_data"
STATEMENT = (
    "I reached home at approximately 11:00 PM. I switched off my phone at 11:15 PM. "
    "I did not contact Vikram after reaching home."
)
POLICY = (
    "Hostel Security Policy\n"
    "Clause 4. Every visitor must sign the register at Gate 1 before entering.\n"
    "Clause 7. Guards must record vehicle numbers of all vehicles entering after 10 PM.\n"
)


class FakeProvider:
    label = "Fake Gemini (test)"
    method = "llm:gemini"

    def __init__(self, gaps: list[dict], fail: bool = False) -> None:
        self.gaps = gaps
        self.fail = fail
        self.prompts: dict[str, str] = {}
        self.calls: list[str] = []

    def generate_json(self, prompt: str, schema: dict, name: str) -> dict:
        self.prompts[name] = prompt
        self.calls.append(name)
        if self.fail:
            raise ServiceUnavailable("Gemini API error 503: overloaded")
        if name == "policy_requirements":
            return {
                "is_policy": True,
                "requirements": [
                    {"requirement": "Visitors must sign the Gate 1 register.", "source_quote": "Every visitor must sign the register at Gate 1",
                     "section": "Clause 4", "applies_to": "Visitors", "evidence_of_compliance": "Gate 1 visitor register"},
                    {"requirement": "Made up.", "source_quote": "This sentence is not in the document",
                     "section": None, "applies_to": None, "evidence_of_compliance": None},
                ],
            }
        return {"gaps": self.gaps}


def _gap(title: str, **kw) -> dict:  # noqa: ANN003
    base = {
        "title": title, "gap_type": "missing_information", "policy_assessment": "not_applicable", "priority": "high",
        "reason": "r", "description": "d", "suggested_evidence": "s",
        "claim_refs": [], "finding_refs": [], "evidence_refs": [], "requirement_refs": [],
    }
    return {**base, **kw}


def _case(client: TestClient) -> str:
    r = client.post("/api/cases", json={
        "case_number": "GAP-T-1", "title": "Gap test", "category": "Other", "incident_date": "2026-03-14",
        "timezone": "Asia/Kolkata",
        "persons": [{"name": "Arjun", "role": "subject", "phone_numbers": ["+91-90000-00001"], "device_ids": ["DEV-ARJ-01"]},
                    {"name": "Vikram", "role": "complainant", "phone_numbers": ["+91-90000-00002"]}],
    })
    cid = r.json()["id"]
    arjun = next(p for p in r.json()["persons"] if p["name"] == "Arjun")
    r = client.post(f"/api/cases/{cid}/statements", data={"title": "Statement of Arjun", "person_id": arjun["id"], "text": STATEMENT})
    assert client.post(f"/api/statements/{r.json()['id']}/extract-claims").status_code == 200
    path = SAMPLE / "calls/arjun_cdr.csv"
    with path.open("rb") as fh:
        assert client.post(f"/api/cases/{cid}/evidence", data={"category": "call"}, files={"file": (path.name, fh, "text/csv")}).status_code == 201
    r = client.post(f"/api/cases/{cid}/evidence", data={"category": "other", "title": "Security policy"},
                    files={"file": ("policy.txt", POLICY.encode(), "text/plain")})
    assert r.status_code == 201, r.text
    return cid


def _use(monkeypatch: pytest.MonkeyPatch, provider: FakeProvider) -> None:
    monkeypatch.setattr("app.services.gaps.get_llm_provider", lambda _settings: provider)


def test_gap_generation(client: TestClient, monkeypatch: pytest.MonkeyPatch) -> None:
    cid = _case(client)
    claims = client.get(f"/api/cases/{cid}/claims").json()
    code = next(c["claim_code"] for c in claims if c["event_type"] == "no_communication")
    gaps = [
        _gap("No call records for Arjun's second phone", claim_refs=[code], evidence_refs=["EV-001"]),
        _gap("Invented reference", claim_refs=["CL-999"]),
        _gap("No references at all"),
        _gap("No call records for Arjuns second phone!", claim_refs=[code]),  # repeat of the first
        _gap("Gate 1 visitor register not obtained", gap_type="policy_requirement", policy_assessment="possible_violation",
             priority="medium", requirement_refs=["REQ-001"]),
        _gap("Policy gap without requirement", gap_type="policy_requirement", policy_assessment="compliance_unverifiable"),
    ]
    fake = FakeProvider(gaps)
    _use(monkeypatch, fake)

    r = client.post(f"/api/cases/{cid}/gaps/analyze")
    assert r.status_code == 200, r.text
    data = r.json()
    run = data["last_run"]
    assert run["status"] == "completed" and run["run_number"] == 1 and run["gaps_created"] == 2
    notes = " ".join(run["validation_notes"])
    assert "CL-999" in notes and "cites no claim" in notes and "repeats" in notes and "quote is not in the document" in notes
    assert "instead of 'possible violation'" in notes

    # the prompt carries the safeguards and the case's real references
    prompt = fake.prompts["evidence_gaps"]
    assert "A missing record is not proof that an event did not happen" in prompt
    assert "Never conclude guilt" in prompt
    assert code in prompt and "F-001" in prompt and "REQ-001" in prompt and "EV-001#1" in prompt

    # one requirement kept (the invented quote was discarded), with its source
    assert [q["requirement_code"] for q in data["requirements"]] == ["REQ-001"]
    assert data["requirements"][0]["evidence_code"] == "EV-002"

    by_title = {g["title"]: g for g in data["gaps"]}
    calls = by_title["No call records for Arjun's second phone"]
    assert calls["gap_code"] == "GAP-001" and calls["status"] == "ai_suggested" and calls["source"] == "ai"
    assert [c["claim_code"] for c in calls["claims"]] == [code] and calls["claims"][0]["paragraph"] == 1
    assert [i["evidence_code"] for i in calls["items"]] == ["EV-001"]
    assert calls["events"][0]["action"] == "suggested" and "run #1" in calls["events"][0]["summary"]
    policy = by_title["Gate 1 visitor register not obtained"]
    # it cited no evidence, so "possible violation" was downgraded
    assert policy["policy_assessment"] == "compliance_unverifiable"
    assert policy["requirements"][0]["source_quote"].startswith("Every visitor must sign")
    assert data["counts"]["awaiting_review"] == 2

    case = client.get(f"/api/cases/{cid}").json()
    assert case["stats"]["gaps_active"] == 2

    # a second run: the document is not read again, the same gaps are not added again
    r = client.post(f"/api/cases/{cid}/gaps/analyze")
    assert r.status_code == 200
    assert r.json()["last_run"]["run_number"] == 2 and r.json()["last_run"]["gaps_created"] == 0
    assert "GAP-001 (ai_suggested)" in fake.prompts["evidence_gaps"]
    assert len(r.json()["requirements"]) == 1

    actions = {e["action"] for e in client.get("/api/audit", params={"case_id": cid, "limit": 500}).json()["items"]}
    assert {"gap.suggested", "gaps.analysis_completed", "policy.requirements_extracted"} <= actions


def test_gap_generation_failure_is_reported(client: TestClient, monkeypatch: pytest.MonkeyPatch) -> None:
    cid = _case(client)
    _use(monkeypatch, FakeProvider([], fail=True))
    r = client.post(f"/api/cases/{cid}/gaps/analyze")
    assert r.status_code == 503 and "overloaded" in r.json()["detail"]
    data = client.get(f"/api/cases/{cid}/gaps").json()
    assert data["last_run"]["status"] == "failed" and "overloaded" in data["last_run"]["error"]
    assert data["gaps"] == []


def test_needs_ai_provider_and_access(client: TestClient) -> None:
    cid = _case(client)
    r = client.post(f"/api/cases/{cid}/gaps/analyze")  # tests run with LLM_PROVIDER=none
    assert r.status_code == 503 and "LLM_PROVIDER=gemini" in r.json()["detail"]
    data = client.get(f"/api/cases/{cid}/gaps").json()
    assert data["ai_configured"] is False and data["last_run"] is None
    assert client.get("/api/cases/not-a-case/gaps").status_code == 404


# ---- retries ------------------------------------------------------------------------


class _Settings:
    from pydantic import SecretStr

    gemini_api_key = SecretStr("test-key")
    gemini_model = "test-model"
    llm_timeout_seconds = 5


def _gemini(monkeypatch: pytest.MonkeyPatch, statuses: list[int]) -> tuple[list[int], list[float], object]:
    """A Gemini provider whose HTTP calls answer with these statuses in turn (200 = valid JSON)."""
    import httpx

    from app.ai import providers

    calls: list[int] = []
    waits: list[float] = []

    def post(url: str, **_kw: object) -> httpx.Response:
        status = statuses[min(len(calls), len(statuses) - 1)]
        calls.append(status)
        body = {"candidates": [{"content": {"parts": [{"text": '{"gaps": []}'}]}}]} if status == 200 else {"error": {"code": status}}
        return httpx.Response(status, json=body, request=httpx.Request("POST", url))

    monkeypatch.setattr(providers.httpx, "post", post)
    monkeypatch.setattr(providers, "sleep", waits.append)
    return calls, waits, providers.GeminiProvider(_Settings())  # type: ignore[arg-type]


def test_temporary_errors_are_retried_with_backoff(monkeypatch: pytest.MonkeyPatch) -> None:
    calls, waits, gemini = _gemini(monkeypatch, [503, 429, 200])
    assert gemini.generate_json("p", {"type": "object"}, "x") == {"gaps": []}
    assert calls == [503, 429, 200] and waits == [2.0, 4.0]


def test_retries_stop_after_three_attempts(monkeypatch: pytest.MonkeyPatch) -> None:
    from app.ai.providers import TemporaryLLMError

    calls, waits, gemini = _gemini(monkeypatch, [503])
    with pytest.raises(TemporaryLLMError, match="gave up after 3 attempts"):
        gemini.generate_json("p", {"type": "object"}, "x")
    assert len(calls) == 3 and waits == [2.0, 4.0]


@pytest.mark.parametrize("status", [400, 401, 403, 404, 500])
def test_permanent_errors_are_not_retried(monkeypatch: pytest.MonkeyPatch, status: int) -> None:
    from app.ai.providers import TemporaryLLMError

    calls, waits, gemini = _gemini(monkeypatch, [status])
    with pytest.raises(ServiceUnavailable) as exc:
        gemini.generate_json("p", {"type": "object"}, "x")
    assert not isinstance(exc.value, TemporaryLLMError)
    assert calls == [status] and waits == []


def test_claim_extraction_is_not_retried(monkeypatch: pytest.MonkeyPatch) -> None:
    calls, waits, gemini = _gemini(monkeypatch, [503])
    with pytest.raises(ServiceUnavailable):
        gemini.extract("p")  # type: ignore[attr-defined]
    assert calls == [503] and waits == []


# ---- scanned PDFs, policy assessment, duplicates, failures --------------------------


def _blank_pdf() -> bytes:
    """A PDF with a page but no text layer, as a scanned document without OCR would be."""
    import io

    from pypdf import PdfWriter

    writer = PdfWriter()
    writer.add_blank_page(width=595, height=842)
    buffer = io.BytesIO()
    writer.write(buffer)
    return buffer.getvalue()


def _set_status(gap_id: str, status: str) -> None:
    from app.db.session import get_sessionmaker
    from app.models import EvidenceGap

    with get_sessionmaker()() as db:
        db.get(EvidenceGap, gap_id).status = status
        db.commit()


def test_scanned_pdf_is_not_read(client: TestClient, monkeypatch: pytest.MonkeyPatch) -> None:
    cid = _case(client)
    r = client.post(f"/api/cases/{cid}/evidence", data={"category": "other", "title": "Scanned policy"},
                    files={"file": ("scan.pdf", _blank_pdf(), "application/pdf")})
    assert r.status_code == 201, r.text
    scan_code = r.json()["evidence_code"]
    notes = " ".join(r.json()["processing_notes"])
    assert "no text was found" in notes and "no OCR" in notes and "text extracted" not in notes
    fake = FakeProvider([])
    _use(monkeypatch, fake)
    run = client.post(f"/api/cases/{cid}/gaps/analyze").json()["last_run"]
    # only the text policy was sent to the AI; the scanned one is reported, not guessed at
    assert fake.calls.count("policy_requirements") == 1
    assert any(n.startswith(f"{scan_code}: no text could be read") for n in run["validation_notes"])


def test_policy_violation_needs_evidence(client: TestClient, monkeypatch: pytest.MonkeyPatch) -> None:
    cid = _case(client)
    claims = client.get(f"/api/cases/{cid}/claims").json()
    code = claims[0]["claim_code"]
    fake = FakeProvider([
        # no register in the case: a claim and the requirement only, which is not evidence of a breach
        _gap("Gate 1 register entries for 14 March are missing", gap_type="policy_requirement",
             policy_assessment="possible_violation", requirement_refs=["REQ-001"], claim_refs=[code]),
        # the model left the assessment out
        _gap("Vehicle log after 10 PM not available", gap_type="policy_requirement",
             policy_assessment="not_applicable", requirement_refs=["REQ-001"]),
        # cites an evidence record: kept as a possible violation for the investigator to check
        _gap("Call at 23:40 conflicts with the visitor rule", gap_type="policy_requirement",
             policy_assessment="possible_violation", requirement_refs=["REQ-001"], evidence_refs=["EV-001#1"]),
        # not a policy gap: any assessment is dropped
        _gap("Identity of caller not established", policy_assessment="possible_violation", claim_refs=[code]),
    ])
    _use(monkeypatch, fake)
    data = client.post(f"/api/cases/{cid}/gaps/analyze").json()
    got = {g["title"]: g["policy_assessment"] for g in data["gaps"]}
    assert got == {
        "Gate 1 register entries for 14 March are missing": "compliance_unverifiable",
        "Vehicle log after 10 PM not available": "compliance_unverifiable",
        "Call at 23:40 conflicts with the visitor rule": "possible_violation",
        "Identity of caller not established": "not_applicable",
    }
    assert "Lack of a record means unverifiable, never a violation" in fake.prompts["evidence_gaps"]


def test_duplicates_across_runs(client: TestClient, monkeypatch: pytest.MonkeyPatch) -> None:
    cid = _case(client)
    claims = client.get(f"/api/cases/{cid}/claims").json()
    code = next(c["claim_code"] for c in claims if c["event_type"] == "no_communication")
    other = next(c["claim_code"] for c in claims if c["claim_code"] != code)
    calls = dict(claim_refs=[code], evidence_refs=["EV-001"])
    policy = dict(gap_type="policy_requirement", policy_assessment="compliance_unverifiable", priority="medium", requirement_refs=["REQ-001"])
    _use(monkeypatch, FakeProvider([
        _gap("No call records for Arjun's second phone", **calls),
        _gap("Gate 1 visitor register not obtained", **policy),
    ]))
    first = client.post(f"/api/cases/{cid}/gaps/analyze").json()
    assert first["last_run"]["gaps_created"] == 2
    gap_ids = {g["title"]: g["id"] for g in first["gaps"]}

    # second run: reworded versions of both, plus one new gap
    _use(monkeypatch, FakeProvider([
        _gap("Call records missing for Arjun's second phone", **calls),  # same items, reworded
        _gap("Gate-1 visitor register has not been obtained.", **policy),  # near-identical wording
        _gap("Arjun's call records not yet obtained from the operator", **calls),  # same items, reworded again
        _gap("Witness for the arrival at home not identified", claim_refs=[other]),  # genuinely new
    ]))
    second = client.post(f"/api/cases/{cid}/gaps/analyze").json()
    assert second["last_run"]["gaps_created"] == 1, second["last_run"]["validation_notes"]
    assert sum("repeats the gap" in n for n in second["last_run"]["validation_notes"]) == 3
    assert len(second["gaps"]) == 3

    # a gap the investigator rejected is not suggested again
    _set_status(gap_ids["No call records for Arjun's second phone"], "rejected")
    _use(monkeypatch, FakeProvider([_gap("No call records for Arjun's second phone", **calls)]))
    third = client.post(f"/api/cases/{cid}/gaps/analyze").json()
    assert third["last_run"]["gaps_created"] == 0 and len(third["gaps"]) == 3

    # a different subject with a similar sentence shape is not a duplicate
    _use(monkeypatch, FakeProvider([_gap("No CCTV footage for Arjun's residence gate", claim_refs=[other])]))
    fourth = client.post(f"/api/cases/{cid}/gaps/analyze").json()
    assert fourth["last_run"]["gaps_created"] == 1


def test_failed_run_keeps_earlier_gaps(client: TestClient, monkeypatch: pytest.MonkeyPatch) -> None:
    from app.ai.providers import TemporaryLLMError

    cid = _case(client)
    code = client.get(f"/api/cases/{cid}/claims").json()[0]["claim_code"]
    _use(monkeypatch, FakeProvider([
        _gap("No call records for Arjun's second phone", claim_refs=[code], evidence_refs=["EV-001"]),
        _gap("Gate 1 visitor register not obtained", gap_type="policy_requirement",
             policy_assessment="compliance_unverifiable", requirement_refs=["REQ-001"]),
    ]))
    before = client.post(f"/api/cases/{cid}/gaps/analyze").json()
    # an investigator has since worked on one of them
    _set_status(before["gaps"][0]["id"], "open")
    before = client.get(f"/api/cases/{cid}/gaps").json()

    class Overloaded(FakeProvider):
        def generate_json(self, prompt: str, schema: dict, name: str) -> dict:
            raise TemporaryLLMError("Gemini API error 503: high demand (gave up after 3 attempts)")

    _use(monkeypatch, Overloaded([]))
    r = client.post(f"/api/cases/{cid}/gaps/analyze")
    assert r.status_code == 503 and "high demand" in r.json()["detail"]
    after = client.get(f"/api/cases/{cid}/gaps").json()

    assert after["last_run"]["status"] == "failed" and after["last_run"]["run_number"] == 2
    strip = lambda d: [(g["id"], g["gap_code"], g["status"], g["title"], len(g["events"]), len(g["claims"]), len(g["requirements"])) for g in d["gaps"]]  # noqa: E731
    assert strip(after) == strip(before)
    assert after["counts"] == before["counts"] == {"awaiting_review": 1, "open": 1, "reassess": 0, "resolved": 0, "tasks_awaiting_review": 0}
    assert after["requirements"] == before["requirements"]
    assert client.get(f"/api/cases/{cid}").json()["stats"]["gaps_active"] == 2
