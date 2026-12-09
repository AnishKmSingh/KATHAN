"""Unit tests for the deterministic demonstration fallback extractor (no database)."""

from app.ai import fallback
from app.ai.schema import ExtractionPayload

PERSONS = [fallback.PersonRef("Arjun", []), fallback.PersonRef("Vikram", ["Vicky"])]
ARJUN = (
    "I reached home at approximately 11:00 PM. I switched off my phone at 11:15 PM. "
    "I did not contact Vikram after reaching home."
)


def test_arjun_statement_is_split_into_three_typed_claims() -> None:
    payload = fallback.extract(ARJUN, "Arjun", PERSONS, [])
    assert isinstance(payload, ExtractionPayload)
    claims = payload.claims
    assert [c.event_type for c in claims] == ["arrival", "device_off", "no_communication"]

    arrival, off, no_contact = claims
    assert arrival.start_time == "23:00" and arrival.time_precision == "approximate"
    assert arrival.location_text == "home"
    assert off.start_time == "23:15" and off.time_precision == "exact"
    assert no_contact.polarity == "negated"
    assert no_contact.counterpart_name == "Vikram"
    # "after reaching home" is anchored to claim 1 and marked as inferred, never invented
    assert no_contact.relative_to_claim == 1
    assert no_contact.start_time is None
    assert "time_start" in no_contact.inferred_fields
    assert no_contact.is_explicit is False


def test_original_sentences_are_verbatim_substrings() -> None:
    for claim in fallback.extract(ARJUN, "Arjun", PERSONS, []).claims:
        assert claim.original_sentence in ARJUN


def test_no_times_or_dates_are_invented() -> None:
    claims = fallback.extract("I called Vikram.", "Arjun", PERSONS, []).claims
    assert len(claims) == 1
    assert claims[0].event_type == "communication"
    assert claims[0].start_time is None and claims[0].date is None
    assert claims[0].time_precision == "unspecified"


def test_compound_sentence_and_range_and_alias() -> None:
    text = "I reached home around 11 PM and called Vicky after midnight. I was at home between 1 AM and 2:30 AM."
    claims = fallback.extract(text, "Arjun", PERSONS, []).claims
    types = [c.event_type for c in claims]
    assert types[:2] == ["arrival", "communication"]
    assert claims[1].counterpart_name == "Vikram"
    assert claims[1].start_time == "00:00" and claims[1].time_precision == "after"
    ranged = claims[2]
    assert ranged.time_precision == "range" and (ranged.start_time, ranged.end_time) == ("01:00", "02:30")


def test_fallback_reports_no_confidence() -> None:
    assert all(c.confidence is None for c in fallback.extract(ARJUN, "Arjun", PERSONS, []).claims)
