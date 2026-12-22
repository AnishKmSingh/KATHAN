"""Search across cases: matches of people and identifiers between the investigator's own cases."""

from datetime import date, datetime
from typing import Literal

from pydantic import BaseModel, Field

SearchKind = Literal["person", "phone", "device", "other", "face"]
VerificationStatus = Literal["confirmed", "rejected", "needs_review"]


class PersonRef(BaseModel):
    id: str
    name: str
    role: str
    aliases: list[str]
    phone_numbers: list[str]
    device_ids: list[str]
    photo_updated_at: datetime | None


class Occurrence(BaseModel):
    """One place where the match was found: a case person, a statement or an evidence file."""

    source_type: Literal["person", "statement", "evidence"]
    source_id: str
    label: str  # e.g. "EV-001 · Call records" or "Statement of Rohan"
    detail: str  # why it matched, e.g. "3 rows with phone number 1000001004"
    matched_value: str
    excerpt: str | None = None  # the words around a match in a statement
    category: str | None = None  # evidence category, e.g. call | gps | wifi
    rows: int | None = None
    first_at: datetime | None = None
    last_at: datetime | None = None
    path: str  # where to open it in KATHAN


class CaseMatch(BaseModel):
    case_id: str
    case_number: str
    title: str
    category: str
    status: str
    incident_date: date | None
    timezone: str
    lead: str | None  # the case owner
    people: list[PersonRef]
    occurrences: list[Occurrence]


class PairLink(BaseModel):
    """Why two cases are connected. Each pair gets its own type; there is no combined score."""

    case_a: str
    case_b: str
    person_a: str | None
    person_b: str | None
    match_type: Literal["exact_identifier", "possible_identity", "name"]
    reasons: list[str]


class Verification(BaseModel):
    status: VerificationStatus
    note: str
    actor_name: str
    created_at: datetime
    case_numbers: list[str]


class CrossCaseEntity(BaseModel):
    key: str  # the kind and the normalised value, e.g. "phone:1000001004"
    kind: SearchKind
    label: str
    value: str
    photo_person_id: str | None
    photo_updated_at: datetime | None
    roles: list[str]
    phone_numbers: list[str]
    device_ids: list[str]
    case_count: int
    statement_count: int
    evidence_count: int
    classifications: list[str]  # exact_identifier | possible_identity | name | human_verified | rejected | needs_review
    insight: str
    links: list[PairLink]
    cases: list[CaseMatch]
    warnings: list[str]  # e.g. another person with the same name but different identifiers
    verification: Verification | None  # the latest decision the investigator may see
    history: list[Verification]


class SearchResult(BaseModel):
    kind: SearchKind
    query: str
    normalized: str
    entities: list[CrossCaseEntity]
    notes: list[str]  # e.g. how faces are compared


class ActivityEntry(BaseModel):
    id: str
    case_id: str | None
    case_number: str | None
    action: str
    summary: str
    actor_name: str
    created_at: datetime


class PhotoChoice(BaseModel):
    person_id: str
    name: str
    role: str
    case_id: str
    case_number: str
    case_title: str
    photo_updated_at: datetime | None


class VerifyRequest(BaseModel):
    kind: SearchKind
    query: str = Field(min_length=1, max_length=200)
    key: str = Field(min_length=3, max_length=300)
    status: VerificationStatus
    note: str = Field(default="", max_length=1000)
