"""The engine must respect negation and who a claim is about, or leave the claim to the investigator."""

from datetime import UTC, date, datetime

import pytest

from app.correlation.rules import Context, evaluate
from app.models import Case, Claim, EvidenceItem, EvidenceRecord, Location, Person
from app.schemas.analysis import CorrelationParams

WHEN = datetime(2026, 3, 14, 17, 30, tzinfo=UTC)
ARJUN = Person(id="p1", case_id="c", name="Arjun", role="subject", aliases=["AJ"], phone_numbers=["+91-90000-00001"], device_ids=["DEV-1"])
VIKRAM = Person(id="p2", case_id="c", name="Vikram", role="complainant", aliases=[], phone_numbers=["+91-90000-00002"], device_ids=[])
HOME = Location(id="l1", case_id="c", name="Home", kind="residence", latitude=12.9345, longitude=77.6244, radius_m=150, associated_person_id="p1", wifi_ssids=[], keywords=[])


def _record(**kw) -> EvidenceRecord:  # noqa: ANN003
    return EvidenceRecord(id=kw["record_type"], evidence_item_id="e1", case_id="c", row_index=1, timestamp=WHEN, parse_warnings=[], raw={}, **kw)


AT_HOME = _record(record_type="location", device_id="DEV-1", latitude=12.9345, longitude=77.6244, accuracy_m=10)
SHUTDOWN = _record(record_type="device_event", device_id="DEV-1", event="shutdown")
CALL = _record(record_type="call", device_id="DEV-1", direction="outgoing", phone_from="+91-90000-00001", phone_to="+91-90000-00002")


def _status(event_type: str, polarity: str = "affirmed", subject: str = "Arjun (speaker)") -> tuple[str, str]:
    claim = Claim(
        id="k", case_id="c", statement_id="s", claim_code="CL-001", sequence=1, speaker="Arjun", original_sentence="…", normalized_claim="…",
        subject=subject, action="…", event_type=event_type, polarity=polarity, location_text="home", location_id="l1",
        counterpart_person_id="p2", claim_date=date(2026, 3, 14), time_text="11 PM", time_start=WHEN, time_precision="exact",
        entities=[], is_explicit=True, inferred_fields=[], extraction_method="manual", review_status="accepted",
    )
    item = EvidenceItem(id="e1", case_id="c", is_synthetic=False, earliest_timestamp=WHEN, latest_timestamp=WHEN, evidence_code="EV-001", title="t", category="gps", original_filename="f", sha256="0" * 64)
    ctx = Context(
        case=Case(id="c", case_number="C", title="t", timezone="Asia/Kolkata"), params=CorrelationParams(),
        persons={"p1": ARJUN, "p2": VIKRAM}, locations=[HOME], records=[AT_HOME, SHUTDOWN, CALL], items={"e1": item},
    )
    draft = evaluate(claim, ctx, ARJUN)
    return draft.status, draft.rule_id


@pytest.mark.parametrize(
    ("event_type", "polarity", "status"),
    [
        ("presence", "affirmed", "consistent"),
        ("presence", "negated", "potential_contradiction"),  # "I was not at home", but the phone was there
        ("absence", "affirmed", "potential_contradiction"),
        ("absence", "negated", "potential_contradiction"),  # how the AI writes "I was not at home"
        ("communication", "affirmed", "consistent"),
        ("communication", "negated", "potential_contradiction"),  # "I did not call Vikram"
        ("no_communication", "negated", "potential_contradiction"),
        ("device_off", "affirmed", "consistent"),
        ("device_off", "negated", "unverifiable"),  # "I did not switch off my phone"
        ("arrival", "affirmed", "consistent"),
        ("arrival", "negated", "unverifiable"),
    ],
)
def test_negation_is_respected(event_type: str, polarity: str, status: str) -> None:
    assert _status(event_type, polarity)[0] == status


@pytest.mark.parametrize("subject", ["gold jewellery and cash", "Vikram", "Arjun's car", "a masked person"])
@pytest.mark.parametrize("event_type", ["presence", "absence", "arrival", "departure", "no_communication"])
def test_the_speakers_records_never_test_a_claim_about_something_else(event_type: str, subject: str) -> None:
    assert _status(event_type, subject=subject) == ("unverifiable", "OTHER-SUBJECT")


@pytest.mark.parametrize("subject", ["Arjun (speaker)", "Arjun", "aj", "Speaker", "I", "", "Arjun and Rohan", "Speaker, Rohan"])
def test_claims_about_the_speaker_are_still_compared(subject: str) -> None:
    assert _status("presence", subject=subject)[0] == "consistent"


def test_subjects_that_are_still_comparable() -> None:
    assert _status("device_off", subject="Arjun's phone")[0] == "consistent"
    assert _status("device_off", subject="Vikram's phone") == ("unverifiable", "OTHER-SUBJECT")
    assert _status("communication", subject="Vikram")[0] == "consistent"  # "Vikram called me"
