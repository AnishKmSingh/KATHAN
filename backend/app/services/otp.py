"""Email one-time codes: sign-up, sign-in, password reset and confirming that a case may be deleted.

Flow: request (sign-up details or an ID/email) -> a 6-digit code is emailed -> verify -> session.
After sign-up investigators normally use their password (services/passwords.py); a code is still
how they confirm their email once, sign in without a password, and reset a forgotten one.
Security: only an HMAC of the code is stored; codes expire, are single-use, allow a limited number
of attempts, and can only be re-sent after a cool-down. Every sign-up and sign-in is audited.
"""

import hashlib
import hmac
import re
import secrets
from datetime import timedelta

from sqlalchemy import func, select, update
from sqlalchemy.orm import Session

from app.core.config import get_settings
from app.core.errors import ConflictError, DomainError, ForbiddenError, NotFoundError, TooManyRequests
from app.db.base import utcnow
from app.models import Case, OtpChallenge, User
from app.services import access, audit, mailer

HOURLY_LIMIT = 10
# Purposes of codes that confirm a deletion. They never sign anyone in.
CASE_DELETE = "case_del"
CASE_ERASE = "case_wipe"
PASSWORD_RESET = "pw_reset"
EMAIL_RE = re.compile(r"^[^@\s]+@[^@\s]+\.[^@\s]+$")


class OtpError(DomainError):
    status_code = 400


def normalize_email(email: str) -> str:
    return email.strip().lower()


def normalize_investigator_id(value: str) -> str:
    return value.strip().upper()


def mask_email(email: str) -> str:
    local, _, domain = email.partition("@")
    shown = local[:2] if len(local) > 2 else local[:1]
    return f"{shown}{'•' * max(2, len(local) - len(shown))}@{domain}"


def _hash(challenge_id: str, code: str) -> str:
    key = get_settings().secret_key.get_secret_value().encode()
    return hmac.new(key, f"{challenge_id}:{code}".encode(), hashlib.sha256).hexdigest()


def _check_rate(db: Session, email: str, purpose: str) -> None:
    s = get_settings()
    now = utcnow()
    latest = db.scalar(
        select(OtpChallenge.created_at)
        .where(OtpChallenge.email == email, OtpChallenge.purpose == purpose)
        .order_by(OtpChallenge.created_at.desc())
        .limit(1)
    )
    if latest is not None:
        wait = s.otp_resend_seconds - int((now - latest).total_seconds())
        if wait > 0:
            raise TooManyRequests(f"Please wait {wait} seconds before requesting another code.")
    recent = db.scalar(
        select(func.count()).select_from(OtpChallenge).where(OtpChallenge.email == email, OtpChallenge.created_at > now - timedelta(hours=1))
    )
    if (recent or 0) >= HOURLY_LIMIT:
        raise TooManyRequests("Too many codes requested for this email. Try again in an hour.")


def _issue(db: Session, *, purpose: str, email: str, name: str, case_number: str | None = None, **fields: str | None) -> OtpChallenge:
    s = get_settings()
    _check_rate(db, email, purpose)
    # Only the newest code is valid.
    db.execute(
        update(OtpChallenge)
        .where(OtpChallenge.email == email, OtpChallenge.purpose == purpose, OtpChallenge.consumed_at.is_(None))
        .values(consumed_at=utcnow())
    )
    code = f"{secrets.randbelow(1_000_000):06d}"
    challenge = OtpChallenge(
        purpose=purpose,
        email=email,
        code_hash="",
        delivery="email",
        expires_at=utcnow() + timedelta(minutes=s.otp_expiry_minutes),
        **fields,
    )
    db.add(challenge)
    db.flush()
    challenge.code_hash = _hash(challenge.id, code)
    challenge.delivery = mailer.send_otp(email, name, code, purpose, case_number)  # raises -> transaction rolled back
    db.commit()
    return challenge


def request_signup(db: Session, investigator_id: str, full_name: str, email: str, password_hash: str | None = None) -> OtpChallenge:
    email = normalize_email(email)
    investigator_id = normalize_investigator_id(investigator_id)
    full_name = " ".join(full_name.split())
    if not EMAIL_RE.match(email):
        raise OtpError("Enter a valid email address.")
    if not get_settings().may_sign_up(email):
        # Individually allowed addresses are never listed here: anyone can read this message.
        domains = ", ".join("@" + d for d in get_settings().allowed_email_domain_list)
        raise ForbiddenError(f"Accounts are limited to official email addresses{f' ({domains})' if domains else ''}.")
    if db.scalar(select(User.id).where(User.email == email)):
        raise ConflictError("An investigator account already uses this email. Sign in instead.")
    if db.scalar(select(User.id).where(func.upper(User.badge_id) == investigator_id)):
        raise ConflictError("This Investigator ID is already registered. Sign in instead.")
    return _issue(
        db, purpose="signup", email=email, name=full_name, investigator_id=investigator_id, full_name=full_name, password_hash=password_hash
    )


def request_login(db: Session, identifier: str, purpose: str = "login") -> OtpChallenge:
    """A code to sign in, or (purpose=pw_reset) to choose a new password."""
    ident = identifier.strip()
    if "@" in ident:
        user = db.scalar(select(User).where(User.email == normalize_email(ident)))
    else:
        user = db.scalar(select(User).where(func.upper(User.badge_id) == normalize_investigator_id(ident)))
    if user is None:
        raise NotFoundError("No investigator account matches that ID or email. Create an account first.")
    if user.is_demo or not user.is_active:
        raise OtpError("This account cannot sign in.")
    return _issue(db, purpose=purpose, email=user.email, name=user.full_name, user_id=user.id)


def request_case_code(db: Session, user: User, case: Case, purpose: str) -> OtpChallenge:
    """Email a code that only this investigator can use, only for this case and this action."""
    return _issue(
        db, purpose=purpose, email=user.email, name=user.full_name, case_number=case.case_number, user_id=user.id, case_id=case.id
    )


def verify_case_code(db: Session, challenge_id: str, code: str, user: User, case: Case, purpose: str) -> None:
    """Raises unless the code is right. The caller commits, so the code is used up together with the action."""
    ch = db.get(OtpChallenge, challenge_id)
    if ch is None or (ch.purpose, ch.user_id, ch.case_id) != (purpose, user.id, case.id):
        raise OtpError("This code is not valid for this action. Request a new code.")
    _check_code(db, ch, code)


def _check_code(db: Session, ch: OtpChallenge, code: str) -> None:
    s = get_settings()
    if ch.consumed_at is not None or ch.expires_at <= utcnow():
        raise OtpError("This code has expired or was already used. Request a new code.")
    if ch.attempts >= s.otp_max_attempts:
        raise OtpError("Too many incorrect attempts. Request a new code.")
    if not hmac.compare_digest(ch.code_hash, _hash(ch.id, code.strip())):
        ch.attempts += 1
        left = s.otp_max_attempts - ch.attempts
        if left <= 0:
            ch.consumed_at = utcnow()
        db.commit()
        raise OtpError(f"Invalid OTP. {left} attempt{'s' if left != 1 else ''} left." if left > 0 else "Too many incorrect attempts. Request a new code.")
    ch.consumed_at = utcnow()


def challenge_user(db: Session, challenge_id: str, purpose: str) -> User | None:
    """The investigator an unused code was sent to, without checking or using up the code."""
    ch = db.get(OtpChallenge, challenge_id)
    if ch is None or ch.purpose != purpose or ch.consumed_at is not None or not ch.user_id:
        return None
    return db.get(User, ch.user_id)


def verify(db: Session, challenge_id: str, code: str, purpose: str | None = None) -> User:
    """Check a sign-up or sign-in code (or, with purpose=pw_reset, a reset code) and return the investigator."""
    ch = db.get(OtpChallenge, challenge_id)
    allowed = (purpose,) if purpose else ("signup", "login")
    if ch is None or ch.purpose not in allowed:
        raise OtpError("This code has expired or was already used. Request a new code.")
    _check_code(db, ch, code)

    if ch.purpose == "signup":
        if db.scalar(select(User.id).where((User.email == ch.email) | (func.upper(User.badge_id) == ch.investigator_id))):
            db.commit()
            raise ConflictError("This email or Investigator ID was registered meanwhile. Sign in instead.")
        user = User(
            email=ch.email, full_name=ch.full_name or ch.email, badge_id=ch.investigator_id, role="Investigator",
            password_hash=ch.password_hash or "!",
        )
        ch.password_hash = None
        db.add(user)
        db.flush()
        access.share_demo_case(db, user)
        audit.record(db, action="user.signup", summary=f"Investigator account created for {user.full_name} ({user.badge_id})", user=user)
        return user

    user = db.get(User, ch.user_id) if ch.user_id else None
    if user is None or not user.is_active:
        db.commit()
        raise OtpError("This account cannot sign in.")
    return user
