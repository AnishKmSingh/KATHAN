"""Preview a case document, then save only the investigator-reviewed draft."""
from datetime import date
from hashlib import sha256
from io import BytesIO
from pathlib import Path

from pydantic import BaseModel, ConfigDict, Field, ValidationError
from pypdf import PdfReader
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.ai import groq_review
from app.ai.extraction import _build_claim
from app.ai.schema import ExtractedClaim
from app.core.errors import ConflictError, ValidationFailed
from app.db.base import utcnow
from app.models import Case, Claim, EvidenceItem, Location, Person, Statement, User
from app.schemas.cases import PersonIn
from app.services import access, audit, evidence, storage

PROMPT = """Extract only explicitly recorded information. Use empty strings or arrays for missing fields.
Return this JSON shape:
{"case_number":"","title":"","category":"","timezone":"","date":"YYYY-MM-DD","location":"","description":"","people":[{"name":"","role":"other","phones":"","devices":""}],
"statements":[{"speaker":"","text":"","claims":[{"quote":"","summary":"","event":"other","start":"","end":"","place":""}]}],
"references":[{"title":"","source":""}]}
Use Case ID for case_number, and IANA timezone. Keep any training disclaimer. When a claim register exists, use its entries once per speaker. Use the incident date. Keep the description about the incident only, excluding evidence contents.
People roles: complainant, witness, victim, person_of_interest, other. Phones and devices are comma-separated.
Preserve statements verbatim, including denials, and use the exact speaker name from people.
Claims are individual assertions with exact substrings as quotes. Events: arrival, departure, presence, absence,
device_on, device_off, communication, no_communication, other. Use HH:MM in local 24h time only when stated.
References list mentioned evidence and its source, never make up an attachment or missing values."""


class Entry(BaseModel):
    model_config = ConfigDict(str_strip_whitespace=True, str_max_length=500)


class Individual(Entry):
    name: str = Field(default="", max_length=200)
    role: str = "other"
    phones: str = ""
    devices: str = ""


class Assertion(Entry):
    quote: str = Field(default="", max_length=4000)
    summary: str = Field(default="", max_length=2000)
    event: str = "other"
    start: str = ""
    end: str = ""
    place: str = Field(default="", max_length=255)


class Account(Entry):
    speaker: str = ""
    text: str = Field(default="", max_length=30000)
    claims: list[Assertion] = Field(default_factory=list, max_length=100)


class Reference(Entry):
    title: str = ""
    source: str = ""


class Draft(Entry):
    case_number: str = ""
    title: str = ""
    category: str = ""
    timezone: str = ""
    date: str = ""
    location: str = Field(default="", max_length=200)
    description: str = Field(default="", max_length=5000)
    people: list[Individual] = Field(default_factory=list, max_length=100)
    statements: list[Account] = Field(default_factory=list, max_length=50)
    references: list[Reference] = Field(default_factory=list, max_length=100)


def local_draft(text: str) -> Draft:
    """Read labelled KATHAN intake sections locally. Leave unrecognised prose for manual review."""
    fields = {"Case ID": "case_number", "Title": "title", "Category": "category",
              "Case timezone": "timezone", "Location": "location", "Incident date": "date"}
    sections = {"CASE DETAILS", "PEOPLE", "STATEMENTS", "CLAIM REGISTER", "EVIDENCE REFERENCE"}
    section = ""
    data = {}
    people, accounts, refs = [], {}, []
    current = None
    description = False
    for raw_line in text.splitlines():
        line = raw_line.strip()
        if line in sections:
            section, current, description = line, None, False
            continue
        key, _, value = line.partition(":")
        value = value.strip()
        if section == "CASE DETAILS":
            if key in fields:
                data[fields[key]] = value
            elif key == "Description":
                data["description"] = value
                description = True
            elif description:
                data["description"] += " " + line
        elif section == "PEOPLE" and "|" in line:
            name, role, *_ = line.split("|")
            people.append(Individual(name=name, role=role))
        elif section == "STATEMENTS":
            if line.startswith("Statement by "):
                name = line.removeprefix("Statement by ").strip()
                current = Account(speaker=name)
                accounts[name] = current
            elif current and line:
                current.text = (current.text + " " + line).strip()
        elif section == "CLAIM REGISTER":
            if line in accounts:
                current = accounts[line]
            elif current and line.count("|") >= 4:
                _, event, start, place, quote = (v.strip() for v in line.split("|", 4))
                quote = quote.strip('"')
                current.claims.append(Assertion(quote=quote, summary=quote, event=event,
                                                start="" if start == "-" else start, place=place))
        elif section == "EVIDENCE REFERENCE":
            if key == "Title":
                refs.append(Reference(title=value))
            elif key == "Source" and refs:
                refs[-1].source = value
    return Draft(**data, people=people, statements=list(accounts.values()), references=refs)


def source(raw: bytes, filename: str) -> str:
    ext = Path(filename).suffix.lower()
    if ext not in (".txt", ".pdf") or not raw or len(raw) > 8 * 1024 * 1024:
        raise ValidationFailed("Choose a non-empty TXT or searchable PDF up to 8 MB.")
    try:
        if ext == ".txt":
            text = raw.decode("utf-8-sig")
        else:
            reader = PdfReader(BytesIO(raw))
            if len(reader.pages) > 80:
                raise ValueError
            text = "\n".join(page.extract_text() or "" for page in reader.pages)
    except Exception:
        raise ValidationFailed("Use UTF-8 text or an unlocked, searchable PDF of up to 80 pages.") from None
    if not text.strip() or len(text) > 50000 or "\x00" in text:
        raise ValidationFailed("Provide readable text up to 50,000 characters. Run OCR on scans first.")
    return text


def preview(case: Case | None, text: str) -> dict:
    try:
        draft = Draft.model_validate(groq_review.ask(PROMPT, {"document": text}))
    except ValidationError:
        raise ValidationFailed("The extracted draft was invalid. Try a shorter, clearly labelled document.") from None
    if case:
        draft.date = str(case.incident_date or draft.date)
        draft.location = case.location or draft.location
        draft.description = case.description or draft.description
    return {"draft": draft.model_dump(), "source": text}


def csv_values(value):
    return [part.strip() for part in value.split(",") if part.strip()]


def apply(db: Session, case: Case, user: User, draft: Draft, raw: bytes, filename: str) -> dict:
    db.refresh(case, with_for_update=True)
    access.require(db, user, case.id, "editor")
    if db.scalar(select(EvidenceItem.id).where(EvidenceItem.case_id == case.id, EvidenceItem.sha256 == sha256(raw).hexdigest())):
        raise ConflictError("This document already exists in Evidence. Review the existing submission.")
    if not (draft.date and draft.location and draft.people and draft.statements):
        raise ValidationFailed("Missing details: incident date, location, people and statements are required.")
    day = date.fromisoformat(draft.date)
    if case.incident_date and case.incident_date != day:
        raise ConflictError("The incident date differs. Check the case before importing.")
    case.incident_date = day
    case.location = case.location or draft.location
    case.description = case.description or draft.description
    places = list(db.scalars(select(Location).where(Location.case_id == case.id)))
    if not any(p.name.casefold() == draft.location.casefold() for p in places):
        places.append(Location(case_id=case.id, name=draft.location))
        db.add(places[-1])
    people = list(db.scalars(select(Person).where(Person.case_id == case.id)))
    speakers = {}
    for row in draft.people:
        key = row.name.casefold()
        matches = [p for p in people if p.name.casefold() == key]
        if not key or key in speakers or len(matches) > 1:
            raise ValidationFailed("Enter distinct, unambiguous names for all people.")
        if matches:
            person = matches[0]
        else:
            info = PersonIn(name=row.name, role=row.role, phone_numbers=csv_values(row.phones), device_ids=csv_values(row.devices))
            person = Person(case_id=case.id, **info.model_dump())
            db.add(person)
            people.append(person)
        speakers[key] = person
    db.flush()
    codes = set(db.scalars(select(Claim.claim_code).where(Claim.case_id == case.id)))
    number = len(codes)
    imported = []
    for row in draft.statements:
        speaker = speakers.get(row.speaker.casefold())
        if not speaker or not row.text or not row.claims:
            raise ValidationFailed("Each statement needs a listed speaker, statement text and at least one claim.")
        statement = Statement(case_id=case.id, person_id=speaker.id, title="Statement of " + speaker.name,
                              source_type="text", text=row.text, reference_date=day, created_by_id=user.id,
                              extraction_status="completed", extraction_method="document_review", extracted_at=utcnow())
        db.add(statement)
        db.flush()
        imported.append(statement.id)
        claims = []
        for index, entry in enumerate(row.claims, 1):
            if not entry.quote or entry.quote not in row.text or not entry.summary or (entry.end and not entry.start):
                raise ValidationFailed("Each claim needs an exact quote, summary and a start time if an end time is given.")
            negative = entry.event in ("absence", "no_communication")
            parsed = ExtractedClaim(
                original_sentence=entry.quote, normalized_claim=entry.summary, subject="speaker",
                action=entry.summary[:255], event_type=entry.event, polarity="negated" if negative else "affirmed",
                location_text=entry.place or None, counterpart_name=None, time_text=entry.start or None,
                date=day.isoformat(), start_time=entry.start or None, end_time=entry.end or None,
                time_precision="range" if entry.end else "exact" if entry.start else "unspecified",
                relative_to_claim=None, entities=[], is_explicit=True, inferred_fields=["date"],
            )
            claim = _build_claim(parsed, index, claims, statement, case, speaker, people, places, day, "document_review")
            number += 1
            while f"CL-{number:03d}" in codes:
                number += 1
            claim.claim_code = f"CL-{number:03d}"
            claim.char_start = row.text.index(entry.quote)
            claim.char_end = claim.char_start + len(entry.quote)
            db.add(claim)
            claims.append(claim)
    if any(not r.title or not r.source for r in draft.references):
        raise ValidationFailed("Enter the title and source of each evidence reference.")
    db.flush()
    description = "Reviewed case document. Referenced materials are not attached." + "".join(
        f"\n- {r.title}: {r.source}" for r in draft.references)
    item = evidence.stage_upload(db, case, user, require_review=True, file=BytesIO(raw), filename=filename,
                                 mime_type="application/pdf" if filename.lower().endswith(".pdf") else "text/plain",
                                 category="other", title=("Case document - " + filename)[:255], source_description=description)
    try:
        audit.record(db, action="evidence.document_import", user=user, case_id=case.id,
                     entity_type="evidence", entity_id=item.id, summary="Imported reviewed case document",
                     details={"statements": imported, "people": [p.id for p in speakers.values()], "sha256": item.sha256})
        db.commit()
    except Exception:
        db.rollback()
        storage.delete_file(item.stored_path)
        raise
    return {"evidence_code": item.evidence_code, "statements": len(imported),
            "claims": sum(len(s.claims) for s in draft.statements)}
