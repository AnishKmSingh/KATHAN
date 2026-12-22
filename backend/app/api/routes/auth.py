from fastapi import APIRouter, Depends

from app.api.deps import DB, CurrentSession, CurrentUser
from app.core.config import get_settings
from app.core.ratelimit import limit_code_requests, limit_password_attempts
from app.core.security import create_access_token, hash_password
from app.models import OtpChallenge
from app.schemas.auth import (
    LoginOtpRequest,
    OtpChallengeOut,
    PasswordChange,
    PasswordLogin,
    PasswordReset,
    SignupRequest,
    TokenResponse,
    UserOut,
    VerifyOtpRequest,
)
from app.schemas.common import Message
from app.services import otp, passwords, users

router = APIRouter(prefix="/auth", tags=["auth"])


def challenge_out(ch: OtpChallenge) -> OtpChallengeOut:
    return OtpChallengeOut(
        challenge_id=ch.id,
        purpose=ch.purpose,  # type: ignore[arg-type]
        email_masked=otp.mask_email(ch.email),
        expires_at=ch.expires_at,
        resend_after_seconds=get_settings().otp_resend_seconds,
        delivery=ch.delivery,  # type: ignore[arg-type]
    )


@router.post("/signup/request-otp", response_model=OtpChallengeOut, dependencies=[Depends(limit_code_requests)])
def signup_request(data: SignupRequest, db: DB) -> OtpChallengeOut:
    """Start creating an investigator account: emails a 6-digit code. The password is used from the next sign-in."""
    passwords.check_password_rules(data.password, email=data.email.strip(), investigator_id=data.investigator_id.strip(), full_name=data.full_name)
    return challenge_out(otp.request_signup(db, data.investigator_id, data.full_name, data.email, hash_password(data.password), data.posting))


def _session(db, user, method: str) -> TokenResponse:  # noqa: ANN001
    token, expires = users.start_session(db, user, method)
    return TokenResponse(access_token=token, expires_at=expires, user=UserOut.model_validate(user))  # type: ignore[arg-type]


@router.post("/login", response_model=TokenResponse, dependencies=[Depends(limit_password_attempts)])
def password_login(data: PasswordLogin, db: DB) -> TokenResponse:
    """Sign in with an Investigator ID or email and a password."""
    return _session(db, passwords.login(db, data.identifier, data.password), "password")


@router.post("/password/request-reset", response_model=OtpChallengeOut, dependencies=[Depends(limit_code_requests)])
def password_reset_request(data: LoginOtpRequest, db: DB) -> OtpChallengeOut:
    """Forgot password: emails a 6-digit code that allows choosing a new password."""
    return challenge_out(otp.request_login(db, data.identifier, purpose=otp.PASSWORD_RESET))


@router.post("/password/reset", response_model=TokenResponse)
def password_reset(data: PasswordReset, db: DB) -> TokenResponse:
    """Check the reset code, set the new password, sign out other sessions and sign in."""
    user = otp.challenge_user(db, data.challenge_id, otp.PASSWORD_RESET)
    if user is not None:  # check the rules before using up the code, so a weak password can be corrected
        passwords.check_password_rules(data.new_password, email=user.email, investigator_id=user.badge_id, full_name=user.full_name)
    user = otp.verify(db, data.challenge_id, data.code, purpose=otp.PASSWORD_RESET)
    passwords.set_password(db, user, data.new_password, current_password=None, reason="reset")
    return _session(db, user, "password reset by email code")


@router.post("/password", response_model=TokenResponse)
def change_password(data: PasswordChange, db: DB, user: CurrentUser) -> TokenResponse:
    """Set a first password, or change it (needs the current one). Other sessions are signed out; a new one starts here."""
    passwords.set_password(db, user, data.new_password, current_password=data.current_password, reason="change")
    db.commit()
    token, expires = create_access_token(user.id, user.session_version)
    return TokenResponse(access_token=token, expires_at=expires, user=UserOut.model_validate(user))  # type: ignore[arg-type]


@router.post("/login/request-otp", response_model=OtpChallengeOut, dependencies=[Depends(limit_code_requests)])
def login_request(data: LoginOtpRequest, db: DB) -> OtpChallengeOut:
    """Sign in with an Investigator ID or email: emails a 6-digit code."""
    return challenge_out(otp.request_login(db, data.identifier))


@router.post("/verify-otp", response_model=TokenResponse)
def verify(data: VerifyOtpRequest, db: DB) -> TokenResponse:
    """Check the code; creates the account (sign-up) and starts a session."""
    user = otp.verify(db, data.challenge_id, data.code)
    passwords.reset_failures(user)  # a confirmed email also lifts a password pause
    return _session(db, user, "email code")


@router.get("/me", response_model=UserOut)
def me(user: CurrentUser) -> UserOut:
    return UserOut.model_validate(user)


@router.post("/logout", response_model=Message)
def logout(db: DB, user: CurrentUser, token: CurrentSession) -> Message:
    users.end_session(db, user, token)
    return Message(message="Signed out.")
