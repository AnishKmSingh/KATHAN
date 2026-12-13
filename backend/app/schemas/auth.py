from datetime import datetime

from typing import Literal

from pydantic import BaseModel, Field

from app.schemas.common import ORMModel


class SignupRequest(BaseModel):
    investigator_id: str = Field(
        min_length=3, max_length=30, pattern=r"^\s*[A-Za-z0-9][A-Za-z0-9\-/]*\s*$",
        description="Letters, numbers, '-' or '/' (e.g. DIU-2041)",
    )
    full_name: str = Field(min_length=2, max_length=200)
    email: str = Field(min_length=5, max_length=255)


class LoginOtpRequest(BaseModel):
    identifier: str = Field(min_length=3, max_length=255, description="Investigator ID or email")


class OtpChallengeOut(BaseModel):
    challenge_id: str
    purpose: Literal["signup", "login", "case_del", "case_wipe"]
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
    department: str | None
    is_demo: bool
    last_login_at: datetime | None
    created_at: datetime


class TokenResponse(BaseModel):
    access_token: str
    token_type: str = "bearer"
    expires_at: datetime
    user: UserOut
