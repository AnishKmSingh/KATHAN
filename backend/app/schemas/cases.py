from datetime import date, datetime
from typing import Annotated, Literal

from pydantic import BaseModel, Field, SecretStr, computed_field, field_validator

from app.schemas.common import ORMModel

SettableStatus = Literal["active", "under_review", "solved"]  # archived is reached only by archiving a solved case
CASE_STATUS_LABELS: dict[str, str] = {
    "active": "Active",
    "under_review": "Under review",
    "solved": "Solved",
    "archived": "Archived",
}
HoldType = Literal["legal", "investigation"]
HOLD_LABELS: dict[str, str] = {"legal": "Legal hold", "investigation": "Investigation hold"}


def case_status_label(status: str) -> str:
    return CASE_STATUS_LABELS.get(status, status.replace("_", " ").capitalize())
CaseVisibility = Literal["private", "verified"]
CaseRole = Literal["viewer", "analyst", "editor", "owner"]
AssignableRole = Literal["viewer", "analyst", "editor"]  # ownership moves only through OwnerTransfer
PersonRole = Literal["complainant", "victim", "witness", "person_of_interest", "other"]
PERSON_ROLE_LABELS: dict[str, str] = {
    "complainant": "Complainant",
    "victim": "Victim",
    "witness": "Witness",
    "person_of_interest": "Person of interest",
    "other": "Other",
}


def role_label(role: str) -> str:
    return PERSON_ROLE_LABELS.get(role, role.replace("_", " ").capitalize())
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


def _legacy_role(value: object) -> object:
    """'subject' was renamed 'person_of_interest'; older clients may still send it."""
    return "person_of_interest" if value == "subject" else value


class PersonIn(BaseModel):
    name: str = Field(min_length=1, max_length=200)
    role: PersonRole = "other"
    aliases: list[str] = []
    phone_numbers: list[str] = []
    device_ids: list[str] = []
    notes: str = ""

    _clean = field_validator("aliases", "phone_numbers", "device_ids")(_clean_list)
    _role = field_validator("role", mode="before")(_legacy_role)


class PersonUpdate(BaseModel):
    name: str | None = Field(default=None, min_length=1, max_length=200)
    role: PersonRole | None = None
    aliases: list[str] | None = None
    phone_numbers: list[str] | None = None
    device_ids: list[str] | None = None
    notes: str | None = None

    _role = field_validator("role", mode="before")(_legacy_role)


class PersonOut(ORMModel):
    id: str
    case_id: str
    name: str
    role: str
    aliases: list[str]
    phone_numbers: list[str]
    device_ids: list[str]
    notes: str
    # The photograph itself is only available from GET /persons/{id}/photo, to signed-in case members.
    photo_updated_at: datetime | None = None

    @computed_field
    @property
    def has_photo(self) -> bool:
        return self.photo_updated_at is not None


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


CaseNumber = Annotated[str, Field(min_length=3, max_length=50, pattern=r"^[A-Za-z0-9][A-Za-z0-9_\-/]*$")]


class CaseCreate(BaseModel):
    case_number: CaseNumber
    title: str = Field(min_length=3, max_length=255)
    description: str = Field(default="", max_length=5000)
    category: str = Field(min_length=2, max_length=80)
    incident_date: date | None = None
    location: str | None = Field(default=None, max_length=255)
    timezone: str = "Asia/Kolkata"
    persons: list[PersonIn] = []


class CaseUpdate(BaseModel):
    """Case details. The status is changed through CaseStatusChange, so every change is confirmed and audited."""

    title: str | None = Field(default=None, min_length=3, max_length=255)
    description: str | None = Field(default=None, max_length=5000)
    category: str | None = None
    incident_date: date | None = None
    location: str | None = None
    timezone: str | None = None


class CaseStatusChange(BaseModel):
    status: SettableStatus
    # Marking a case solved closes the investigation: the investigator must confirm it explicitly.
    confirm_solved: bool = False
    note: str = Field(default="", max_length=500)


class CaseUrgency(BaseModel):
    is_urgent: bool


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
    status_changed_at: datetime | None = None
    solved_at: datetime | None = None
    is_urgent: bool = False
    hold_type: HoldType | None = None
    incident_date: date | None
    location: str | None
    timezone: str
    is_synthetic: bool
    created_at: datetime
    updated_at: datetime
    last_accessed_at: datetime | None
    stats: CaseStats = CaseStats()
    my_role: CaseRole | None = None  # the signed-in investigator's role in this case


class CaseDetail(CaseSummary):
    description: str
    visibility: CaseVisibility
    created_by_name: str | None = None
    status_changed_by_name: str | None = None
    hold_reason: str | None = None
    hold_placed_at: datetime | None = None
    hold_placed_by_name: str | None = None
    persons: list[PersonOut]
    locations: list[LocationOut]


class CaseTitleMatch(ORMModel):
    id: str
    case_number: str


class CaseVisibilityChange(BaseModel):
    visibility: CaseVisibility
    confirm: bool = Field(default=False, description="Needed to share: it shows victims' and witnesses' details to others")


class CaseArchive(BaseModel):
    confirm: bool = False


class HoldIn(BaseModel):
    type: HoldType
    reason: str = Field(min_length=3, max_length=500)


class PasswordConfirm(BaseModel):
    """High-impact actions ask for the account password again. It is checked and then forgotten."""

    password: SecretStr = Field(max_length=128)


class CaseNumberChange(PasswordConfirm):
    case_number: CaseNumber


class OwnerTransfer(PasswordConfirm):
    member_id: str = Field(min_length=1, max_length=36)


class DeletionVerify(PasswordConfirm):
    # Set only for a case that should never have existed: says why. Skips the status and retention rules.
    mistake_note: str = Field(default="", max_length=500)


class DeletionCheck(BaseModel):
    can_delete: bool
    reasons: list[str]  # why not; empty when can_delete
    deletable_from: datetime | None  # end of the retention period; empty while the case is open
    retention_days: int
    mistake_reasons: list[str]  # why it cannot be deleted as "created by mistake"; empty when it can
    has_password: bool


class AffectedData(BaseModel):
    label: str
    count: int | None  # None = a view built from the other records


class DeletionVerified(BaseModel):
    """Shown on the final confirmation screen. Nothing has been deleted yet."""

    verification_token: str
    expires_at: datetime
    case_number: str
    title: str
    status: str
    statements: int
    evidence_items: int
    affected: list[AffectedData]
    warning: str


class DeletionConfirm(BaseModel):
    verification_token: str = Field(min_length=1, max_length=2000)
    case_number: str = Field(min_length=1, max_length=50, description="The Case ID, typed by the investigator")
    confirm: bool = False


class MemberRoleUpdate(BaseModel):
    role: AssignableRole


class MemberAdd(MemberRoleUpdate):
    identifier: str = Field(min_length=3, max_length=255, description="Email or Investigator ID of a registered investigator")


class MemberOut(BaseModel):
    id: str
    user_id: str
    full_name: str
    investigator_id: str | None
    is_verified: bool
    email: str | None  # only shown to the owner
    role: CaseRole
    added_by_name: str | None
    created_at: datetime
    updated_at: datetime
