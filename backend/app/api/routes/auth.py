from fastapi import APIRouter

from app.api.deps import DB, CurrentUser
from app.core.config import get_settings
from app.models import OtpChallenge
from app.schemas.auth import LoginOtpRequest, OtpChallengeOut, SignupRequest, TokenResponse, UserOut, VerifyOtpRequest
from app.schemas.common import Message
from app.services import audit, otp, users

router = APIRouter(prefix="/auth", tags=["auth"])


def _challenge_out(ch: OtpChallenge) -> OtpChallengeOut:
    return OtpChallengeOut(
        challenge_id=ch.id,
        purpose=ch.purpose,  # type: ignore[arg-type]
        email_masked=otp.mask_email(ch.email),
        expires_at=ch.expires_at,
        resend_after_seconds=get_settings().otp_resend_seconds,
        delivery=ch.delivery,  # type: ignore[arg-type]
    )


@router.post("/signup/request-otp", response_model=OtpChallengeOut)
def signup_request(data: SignupRequest, db: DB) -> OtpChallengeOut:
    """Start creating an investigator account: emails a 6-digit code."""
    return _challenge_out(otp.request_signup(db, data.investigator_id, data.full_name, data.email))


@router.post("/login/request-otp", response_model=OtpChallengeOut)
def login_request(data: LoginOtpRequest, db: DB) -> OtpChallengeOut:
    """Sign in with an Investigator ID or email: emails a 6-digit code."""
    return _challenge_out(otp.request_login(db, data.identifier))


@router.post("/verify-otp", response_model=TokenResponse)
def verify(data: VerifyOtpRequest, db: DB) -> TokenResponse:
    """Check the code; creates the account (sign-up) and starts a session."""
    user = otp.verify(db, data.challenge_id, data.code)
    token, expires = users.start_session(db, user, "email code")
    return TokenResponse(access_token=token, expires_at=expires, user=UserOut.model_validate(user))  # type: ignore[arg-type]


@router.get("/me", response_model=UserOut)
def me(user: CurrentUser) -> UserOut:
    return UserOut.model_validate(user)


@router.post("/logout", response_model=Message)
def logout(db: DB, user: CurrentUser) -> Message:
    audit.record(db, action="user.logout", summary=f"{user.full_name} signed out", user=user)
    db.commit()
    return Message(message="Signed out.")
