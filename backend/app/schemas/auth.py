from datetime import datetime

from typing import Literal

from pydantic import model_validator, field_validator, BaseModel, Field, computed_field

from app.core.security import has_password as _has_password

from app.schemas.common import ORMModel


# Application choices, not an official rank hierarchy. Keep shared police grades
# separate from the specialist fields offered by individual units.
POLICE = ["Constable", "Head Constable", "Assistant Sub-Inspector", "Sub-Inspector",
          "Inspector", "DSP", "Additional SP", "SP", "DIG", "IG", "ADGP", "DGP"]
DEPARTMENT_RANKS = {
    "Local Police / Law and Order": POLICE,
    "Crime Branch": POLICE + ["Crime Analyst"],
    "Cyber Crime Cell": POLICE + ["Cybercrime Analyst", "Technical Analyst", "Digital Forensic Examiner"],
    "Forensic Science Laboratory": ["Forensic Expert", "Scientific Officer", "Laboratory Technician", "DNA Analyst", "Toxicologist"],
    "Digital Forensics": ["Digital Forensic Examiner", "Mobile Forensics Analyst", "Malware Analyst", "Forensic Expert", "Technical Analyst"],
    "Criminal Investigation Department": POLICE + ["Crime Analyst", "Forensic Expert"],
    "Traffic Police": POLICE + ["Collision Reconstruction Specialist"],
    "Narcotics Cell": POLICE + ["Narcotics Analyst"],
    "Economic Offences Wing": POLICE + ["Financial Analyst", "Forensic Accountant"],
    "Women and Child Protection Cell": POLICE + ["Counsellor", "Child Protection Specialist"],
    "Anti-Human Trafficking Unit": POLICE + ["Victim Support Specialist"],
    "Anti-Corruption Bureau": POLICE + ["Forensic Accountant", "Financial Analyst"],
    "Special Task Force": POLICE + ["Operations Analyst"],
    "Intelligence Unit": POLICE + ["Intelligence Analyst", "Technical Analyst"],
    "Legal and Prosecution": ["Legal Officer", "Assistant Public Prosecutor", "Public Prosecutor", "Legal Researcher"],
}
DEPARTMENTS = list(DEPARTMENT_RANKS)


class Posting(BaseModel):
    model_config = {"str_strip_whitespace": True, "extra": "forbid"}
    state: str = Field(min_length=2, max_length=70)
    district: str = Field(min_length=2, max_length=70)
    station: str = Field(min_length=2, max_length=100)
    department: str = Field(max_length=100)
    rank: str = Field(min_length=2, max_length=80)
    designation: str = Field(min_length=2, max_length=100)
    reporting_officer: str = Field(default="", max_length=50)

    @field_validator("state", "district", "station")
    @classmethod
    def valid_unit(cls, value: str) -> str:
        if "|" in value or "\x00" in value:
            raise ValueError("Invalid unit name.")
        return value

    @field_validator("department")
    @classmethod
    def known(cls, value: str) -> str:
        if value not in DEPARTMENTS:
            raise ValueError("Select a listed department.")
        return value


class PostingInput(Posting):
    """Validate new submissions without preventing login for older profiles."""

    @model_validator(mode="after")
    def check_rank(self):
        if self.rank not in DEPARTMENT_RANKS[self.department]:
            raise ValueError("Choose a rank or specialist field listed for this department.")
        return self


class SignupRequest(BaseModel):
    posting: PostingInput | None = None
    investigator_id: str = Field(
        min_length=3, max_length=30, pattern=r"^\s*[A-Za-z0-9][A-Za-z0-9\-/]*\s*$",
        description="Letters, numbers, '-' or '/' (e.g. DIU-2041)",
    )
    full_name: str = Field(min_length=2, max_length=200)
    email: str = Field(min_length=5, max_length=255)
    password: str = Field(max_length=128, description="Used to sign in after the email is confirmed")


class LoginOtpRequest(BaseModel):
    identifier: str = Field(min_length=3, max_length=255, description="Investigator ID or email")


class PasswordLogin(BaseModel):
    identifier: str = Field(min_length=3, max_length=255, description="Investigator ID or email")
    password: str = Field(min_length=1, max_length=128)


class PasswordReset(BaseModel):
    challenge_id: str = Field(min_length=1, max_length=36)
    code: str = Field(pattern=r"^\s*\d{6}\s*$")
    new_password: str = Field(max_length=128)


class PasswordChange(BaseModel):
    current_password: str | None = Field(default=None, max_length=128, description="Required when the account already has a password")
    new_password: str = Field(max_length=128)


class OtpChallengeOut(BaseModel):
    challenge_id: str
    purpose: Literal["signup", "login", "pw_reset"]
    email_masked: str
    expires_at: datetime
    resend_after_seconds: int
    delivery: Literal["email", "console"]


class VerifyOtpRequest(BaseModel):
    challenge_id: str = Field(min_length=1, max_length=36)
    code: str = Field(pattern=r"^\s*\d{6}\s*$")


class UserOut(ORMModel):
    id: str
    email: str
    full_name: str
    role: str
    badge_id: str | None
    posting: Posting | None
    posting_status: str
    posting_note: str
    is_supervisor: bool
    department: str | None
    is_demo: bool
    last_login_at: datetime | None
    created_at: datetime
    password_hash: str = Field(default="!", exclude=True)  # never sent; only used for has_password

    @computed_field
    @property
    def has_password(self) -> bool:
        return _has_password(self.password_hash)


class TokenResponse(BaseModel):
    access_token: str
    token_type: str = "bearer"
    expires_at: datetime
    user: UserOut
