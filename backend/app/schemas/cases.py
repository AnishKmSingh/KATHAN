from datetime import date, datetime
from typing import Literal

from pydantic import BaseModel, Field, field_validator

from app.schemas.common import ORMModel

CaseStatus = Literal["active", "under_review", "closed"]
PersonRole = Literal["complainant", "subject", "witness", "other"]
CASE_CATEGORIES = [
    "Assault",
    "Burglary",
    "Cybercrime",
    "Fraud",
    "Harassment",
    "Missing Person",
    "Theft",
    "Threat / Intimidation",
    "Other",
]


def _clean_list(values: list[str]) -> list[str]:
    return [v.strip() for v in values if v and v.strip()]


class PersonIn(BaseModel):
    name: str = Field(min_length=1, max_length=200)
    role: PersonRole = "other"
    aliases: list[str] = []
    phone_numbers: list[str] = []
    device_ids: list[str] = []
    notes: str = ""

    _clean = field_validator("aliases", "phone_numbers", "device_ids")(_clean_list)


class PersonUpdate(BaseModel):
    name: str | None = Field(default=None, min_length=1, max_length=200)
    role: PersonRole | None = None
    aliases: list[str] | None = None
    phone_numbers: list[str] | None = None
    device_ids: list[str] | None = None
    notes: str | None = None


class PersonOut(ORMModel):
    id: str
    case_id: str
    name: str
    role: str
    aliases: list[str]
    phone_numbers: list[str]
    device_ids: list[str]
    notes: str


class LocationIn(BaseModel):
    name: str = Field(min_length=1, max_length=200)
    kind: str = "place"
    latitude: float | None = Field(default=None, ge=-90, le=90)
    longitude: float | None = Field(default=None, ge=-180, le=180)
    radius_m: float = Field(default=200, gt=0, le=50_000)
    associated_person_id: str | None = None
    wifi_ssids: list[str] = []
    keywords: list[str] = []


class LocationOut(ORMModel):
    id: str
    case_id: str
    name: str
    kind: str
    latitude: float | None
    longitude: float | None
    radius_m: float
    associated_person_id: str | None
    wifi_ssids: list[str]
    keywords: list[str]


class CaseCreate(BaseModel):
    case_number: str = Field(min_length=3, max_length=50, pattern=r"^[A-Za-z0-9][A-Za-z0-9_\-/]*$")
    title: str = Field(min_length=3, max_length=255)
    description: str = Field(default="", max_length=5000)
    category: str = Field(min_length=2, max_length=80)
    incident_date: date | None = None
    location: str | None = Field(default=None, max_length=255)
    timezone: str = "Asia/Kolkata"
    persons: list[PersonIn] = []


class CaseUpdate(BaseModel):
    title: str | None = Field(default=None, min_length=3, max_length=255)
    description: str | None = Field(default=None, max_length=5000)
    category: str | None = None
    status: CaseStatus | None = None
    incident_date: date | None = None
    location: str | None = None
    timezone: str | None = None


class CaseStats(BaseModel):
    statements: int = 0
    claims: int = 0
    claims_pending_review: int = 0
    evidence_items: int = 0
    evidence_records: int = 0
    findings: int = 0
    potential_contradictions: int = 0
    findings_pending_review: int = 0
    reports: int = 0
    last_analysis_at: datetime | None = None


class CaseSummary(ORMModel):
    id: str
    case_number: str
    title: str
    category: str
    status: str
    incident_date: date | None
    location: str | None
    timezone: str
    is_synthetic: bool
    created_at: datetime
    updated_at: datetime
    last_accessed_at: datetime | None
    stats: CaseStats = CaseStats()


class CaseDetail(CaseSummary):
    description: str
    created_by_name: str | None = None
    persons: list[PersonOut]
    locations: list[LocationOut]
