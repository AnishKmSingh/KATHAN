"""Claim extraction orchestration.

1. Pick the source: configured LLM provider, else the labelled deterministic fallback.
2. Validate the structured output (Pydantic schema).
3. Normalise: locate each claim in the source text (character offsets), resolve
   people/places against the case, and turn local clock times into timezone-aware
   timestamps. Every value that was *inferred* rather than stated is recorded in
   `inferred_fields`, so the UI never presents an inferred time as stated.
"""

import re
from datetime import date, datetime, time, timedelta

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.ai import fallback
from app.ai.providers import get_llm_provider, render_prompt
from app.ai.schema import ExtractedClaim, ExtractionPayload
from app.core.config import get_settings
from app.core.errors import ValidationFailed
from app.core.timeutil import get_zone
from app.db.base import utcnow
from app.models import Case, Claim, Location, Person, Statement, User
from app.schemas.cases import role_label
from app.services import audit

METHOD_LABELS = {
    "document_review": "Reviewed document import",
    "llm:openai": "AI extraction — OpenAI",
    "llm:groq": "AI extraction — Groq",
    "llm:gemini": "AI extraction — Google Gemini",
    "demo_fallback": fallback.LABEL,
    "manual": "Entered manually by investigator",
}
_SELF_HOME = {"home", "my home", "my house", "my residence", "my place", "my flat"}
_EARLY_MORNING_CUTOFF = 6  # times before 06:00 with no stated date are read as "the following night"


def _locate(text: str, sentence: str, search_from: int) -> tuple[int | None, int | None]:
    """Find the claim's source span in the statement text (exact, then whitespace/case-insensitive)."""
    if not sentence:
        return None, None
    idx = text.find(sentence, search_from)
    if idx < 0:
        idx = text.find(sentence)
    if idx >= 0:
        return idx, idx + len(sentence)
    pattern = r"\s+".join(re.escape(tok) for tok in sentence.split())
    m = re.search(pattern, text, re.IGNORECASE)
    return (m.start(), m.end()) if m else (None, None)


def _resolve_person(name: str | None, persons: list[Person], speaker: Person | None) -> Person | None:
    if not name:
        return None
    needle = name.strip().lower()
    for p in persons:
        if speaker and p.id == speaker.id:
            continue
        candidates = [p.name, *(p.aliases or [])]
        if any(c and (c.lower() == needle or c.lower() in needle or needle in c.lower()) for c in candidates):
            return p
    return None


def _resolve_location(text: str | None, locations: list[Location], speaker: Person | None) -> Location | None:
    if not text:
        return None
    needle = text.strip().lower()
    if needle in _SELF_HOME and speaker:
        for loc in locations:
            if loc.associated_person_id == speaker.id and loc.kind == "residence":
                return loc
        return None
    for loc in locations:
        words = [loc.name, *(loc.keywords or [])]
        if any(w and (w.lower() == needle or w.lower() in needle) for w in words):
            return loc
    return None


def _combine(day: date, hhmm: str, tz_name: str) -> datetime:
    h, m = map(int, hhmm.split(":"))
    return datetime.combine(day, time(h, m), tzinfo=get_zone(tz_name))


def _person_refs(persons: list[Person]) -> list[fallback.PersonRef]:
    return [fallback.PersonRef(p.name, list(p.aliases or [])) for p in persons]


def _place_refs(locations: list[Location]) -> list[fallback.PlaceRef]:
    return [fallback.PlaceRef(loc.name, list(loc.keywords or [])) for loc in locations]


def _case_context(case: Case, persons: list[Person], locations: list[Location]) -> str:
    lines = [f"Case: {case.case_number} — {case.title}"]
    for p in persons:
        alias = f" (also: {', '.join(p.aliases)})" if p.aliases else ""
        lines.append(f"- Person: {p.name}{alias}, role: {role_label(p.role)}")
    for loc in locations:
        lines.append(f"- Place: {loc.name}")
    return "\n".join(lines)


def run_extraction(
    db: Session, statement: Statement, user: User | None, force_fallback: bool = False
) -> tuple[str, list[Claim], list[str]]:
    """Extract claims for a statement, replacing previous non-reviewed claims."""
    if not statement.text.strip():
        raise ValidationFailed("The statement has no text yet. Add or review the text/transcript first.")
    settings = get_settings()
    case = db.get(Case, statement.case_id)
    assert case is not None
    persons = list(db.scalars(select(Person).where(Person.case_id == case.id)))
    locations = list(db.scalars(select(Location).where(Location.case_id == case.id)))
    speaker = db.get(Person, statement.person_id) if statement.person_id else None
    speaker_name = speaker.name if speaker else "Unknown speaker"
    warnings: list[str] = []

    provider = None if force_fallback else get_llm_provider(settings)
    payload: ExtractionPayload
    if provider is not None:
        prompt = render_prompt(
            "claim_extraction.md",
            case_context=_case_context(case, persons, locations),
            speaker=speaker_name,
            statement_text=statement.text,
        )
        try:
            payload = provider.extract(prompt)
            method = provider.method
        except Exception as exc:  # noqa: BLE001  record the failure, never fake an AI result
            statement.extraction_status = "failed"
            statement.extraction_error = str(exc)[:1000]
            audit.record(
                db,
                action="claims.extraction_failed",
                summary=f"AI claim extraction failed for '{statement.title}'",
                user=user,
                case_id=case.id,
                entity_type="statement",
                entity_id=statement.id,
                details={"provider": provider.label, "error": str(exc)[:500]},
            )
            db.commit()
            raise
    else:
        payload = fallback.extract(statement.text, speaker_name, _person_refs(persons), _place_refs(locations))
        method = fallback.METHOD
        if not force_fallback:
            warnings.append("No LLM API key is configured, so the deterministic demonstration fallback was used.")

    # Replace earlier claims of this statement that the investigator has not reviewed.
    for old in list(statement.claims):
        if old.review_status == "pending":
            db.delete(old)
    db.flush()

    next_number = (db.scalar(select(func.count(Claim.id)).where(Claim.case_id == case.id)) or 0) + 1
    existing_codes = set(db.scalars(select(Claim.claim_code).where(Claim.case_id == case.id)))
    ref_date = statement.reference_date or case.incident_date
    created: list[Claim] = []
    cursor = 0
    for index, item in enumerate(payload.claims, start=1):
        claim = _build_claim(item, index, created, statement, case, speaker, persons, locations, ref_date, method)
        claim.char_start, claim.char_end = _locate(statement.text, item.original_sentence, cursor)
        if claim.char_end is not None:
            cursor = claim.char_end
        else:
            warnings.append(f"Claim {index}: the quoted sentence could not be located in the source text.")
        while f"CL-{next_number:03d}" in existing_codes:
            next_number += 1
        claim.claim_code = f"CL-{next_number:03d}"
        existing_codes.add(claim.claim_code)
        next_number += 1
        db.add(claim)
        created.append(claim)

    statement.extraction_status = "completed"
    statement.extraction_method = method
    statement.extraction_error = None
    statement.extracted_at = utcnow()
    audit.record(
        db,
        action="claims.extracted",
        summary=f"Extracted {len(created)} claims from '{statement.title}' — {METHOD_LABELS.get(method, method)}",
        user=user,
        case_id=case.id,
        entity_type="statement",
        entity_id=statement.id,
        details={"method": method, "claims": [c.claim_code for c in created], "warnings": warnings},
    )
    db.commit()
    return method, created, warnings


def _build_claim(
    item: ExtractedClaim,
    index: int,
    previous: list[Claim],
    statement: Statement,
    case: Case,
    speaker: Person | None,
    persons: list[Person],
    locations: list[Location],
    ref_date: date | None,
    method: str,
) -> Claim:
    inferred = list(dict.fromkeys(item.inferred_fields))
    speaker_name = speaker.name if speaker else "Unknown speaker"
    subject = item.subject
    if subject.strip().lower() in {"speaker", "i", "me", speaker_name.lower()}:
        subject = f"{speaker_name} (speaker)"

    # ---- date & time normalisation -------------------------------------------------
    claim_date: date | None = None
    if item.date:
        claim_date = date.fromisoformat(item.date)
    elif ref_date and (item.start_time or item.relative_to_claim):
        claim_date = ref_date
        inferred.append("date")

    start = end = None
    if item.start_time and claim_date:
        day = claim_date
        if not item.date and int(item.start_time[:2]) < _EARLY_MORNING_CUTOFF:
            day = claim_date + timedelta(days=1)  # "12:07 AM" on the night of the reference date
            inferred.append("date_rollover")
            claim_date = day
        start = _combine(day, item.start_time, case.timezone)
        if item.end_time:
            end_day = day + timedelta(days=1) if item.end_time < item.start_time else day
            end = _combine(end_day, item.end_time, case.timezone)
    elif item.relative_to_claim and 1 <= item.relative_to_claim <= len(previous):
        anchor = previous[item.relative_to_claim - 1]
        start = anchor.time_start
        claim_date = anchor.claim_date
        if "time_start" not in inferred:
            inferred.append("time_start")
    if start is None and item.start_time and not claim_date:
        inferred.append("no_reference_date")

    counterpart = _resolve_person(item.counterpart_name, persons, speaker)
    location = _resolve_location(item.location_text, locations, speaker)
    return Claim(
        case_id=case.id,
        statement_id=statement.id,
        claim_code="",
        sequence=index,
        speaker=speaker_name,
        original_sentence=item.original_sentence,
        normalized_claim=item.normalized_claim,
        subject=subject,
        action=item.action,
        event_type=item.event_type,
        polarity=item.polarity,
        location_text=item.location_text,
        location_id=location.id if location else None,
        counterpart_person_id=counterpart.id if counterpart else None,
        claim_date=claim_date,
        time_text=item.time_text,
        time_start=start,
        time_end=end,
        time_precision=item.time_precision,
        entities=[e.model_dump() for e in item.entities],
        # The calendar date is routinely taken from the case/statement reference date;
        # that alone does not make the claim's content inferred (it is still listed).
        is_explicit=item.is_explicit and not (set(inferred) - {"date", "date_rollover"}),
        inferred_fields=inferred,
        extraction_method=method,
        extraction_confidence=item.confidence,
        review_status="pending",
    )
