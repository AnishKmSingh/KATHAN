"""Password sign-in.

An investigator confirms their email once, with a code, when the account is created.
After that they sign in with their Investigator ID or email and a password. An emailed
code remains available: for accounts that have no password yet, and to reset a forgotten one.

Protection: only a salted PBKDF2 hash is stored. After `login_max_failures` wrong passwords
in a row, password sign-in for that account pauses for `login_lock_minutes` (an emailed code
still works). Changing or resetting the password signs out every other session.
"""

from datetime import timedelta

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.core.config import get_settings
from app.core.errors import DomainError, ForbiddenError, TooManyRequests, ValidationFailed
from app.core.security import has_password, hash_password, verify_password
from app.db.base import utcnow
from app.models import User
from app.services import audit
from app.services.otp import normalize_email, normalize_investigator_id

WRONG = "Incorrect email / Investigator ID or password."
# Hash of a random password: checked for unknown accounts too, so both take the same time.
_DUMMY_HASH = hash_password("kathan-timing-equaliser")


class LoginError(DomainError):
    status_code = 401


def check_password_rules(password: str, *, email: str, investigator_id: str | None, full_name: str | None) -> None:
    s = get_settings()
    if len(password) < s.password_min_length:
        raise ValidationFailed(f"Use a password of at least {s.password_min_length} characters.")
    if len(password) > 128:
        raise ValidationFailed("Use a password of at most 128 characters.")
    if len(set(password)) < 4:
        raise ValidationFailed("This password is too easy to guess. Use a mix of words, numbers or symbols.")
    lowered = password.lower()
    personal = [email.lower(), email.split("@")[0].lower(), (investigator_id or "").lower(), *(full_name or "").lower().split()]
    if any(len(p) >= 4 and p in lowered for p in personal):
        raise ValidationFailed("Do not use your name, email or Investigator ID in your password.")
    if lowered in {"password123", "password1234", "1234567890", "qwertyuiop", "kathan12345", "investigator"}:
        raise ValidationFailed("This password is too common. Choose another one.")


def find_user(db: Session, identifier: str) -> User | None:
    ident = identifier.strip()
    if "@" in ident:
        return db.scalar(select(User).where(User.email == normalize_email(ident)))
    return db.scalar(select(User).where(func.upper(User.badge_id) == normalize_investigator_id(ident)))


def _minutes_left(user: User) -> int:
    return max(1, int((user.locked_until - utcnow()).total_seconds() + 59) // 60)  # type: ignore[operator]


def login(db: Session, identifier: str, password: str) -> User:
    """Check the password and return the investigator; the caller starts the session."""
    s = get_settings()
    user = find_user(db, identifier)
    if user is None or user.is_demo or not user.is_active:
        verify_password(password, _DUMMY_HASH)
        raise LoginError(WRONG)
    if user.locked_until and user.locked_until > utcnow():
        raise TooManyRequests(
            f"Too many incorrect passwords. Try again in {_minutes_left(user)} minute(s), or sign in with an email code."
        )
    if not has_password(user.password_hash):
        verify_password(password, _DUMMY_HASH)
        raise LoginError("This account has no password yet. Sign in with an email code, then set a password.")
    if not verify_password(password, user.password_hash):
        if _count_failure(db, user):
            db.commit()
            raise TooManyRequests(
                f"Too many incorrect passwords. Password sign-in is paused for {s.login_lock_minutes} minutes. You can still sign in with an email code."
            )
        db.commit()
        raise LoginError(WRONG)
    reset_failures(user)
    return user


def _count_failure(db: Session, user: User) -> bool:
    """Count a wrong password. Returns True if that pauses password checks for this account."""
    s = get_settings()
    user.failed_logins += 1
    if user.failed_logins < s.login_max_failures:
        return False
    user.failed_logins = 0
    user.locked_until = utcnow() + timedelta(minutes=s.login_lock_minutes)
    audit.record(
        db, action="user.login_paused", user=user,
        summary=f"Password sign-in for {user.full_name} paused for {s.login_lock_minutes} minutes after {s.login_max_failures} wrong passwords",
    )
    return True


def reauthenticate(db: Session, user: User, password: str, *, case_id: str, purpose: str) -> None:
    """Ask a signed-in investigator for their password again before a high-impact action in a case.

    Shares the wrong-password limit with sign-in. The result is recorded, never the password. A failure
    is saved here; after a success the caller commits, together with the action.
    """
    db.refresh(user, with_for_update=True)  # parallel guesses are counted one by one
    problem: DomainError | None = None
    if user.locked_until and user.locked_until > utcnow():
        problem = TooManyRequests(f"Too many incorrect passwords. Try again in {_minutes_left(user)} minute(s).")
    elif not has_password(user.password_hash):
        problem = ForbiddenError("Your account has no password yet. Set one in Settings, then try again.")
    elif not verify_password(password, user.password_hash):
        if _count_failure(db, user):
            problem = TooManyRequests(f"Too many incorrect passwords. Try again in {_minutes_left(user)} minute(s).")
        else:
            problem = ForbiddenError("The password is not correct.")
    else:
        reset_failures(user)
    audit.record(
        db,
        action="case.identity_failed" if problem else "case.identity_verified",
        summary=f"Identity check {'failed' if problem else 'passed'}, to {purpose}",
        user=user, case_id=case_id, entity_type="case", entity_id=case_id,
        details={"result": "failure" if problem else "success", "method": "account password", "purpose": purpose},
    )
    if problem:
        db.commit()
        raise problem


def reset_failures(user: User) -> None:
    user.failed_logins = 0
    user.locked_until = None


def set_password(db: Session, user: User, new_password: str, *, current_password: str | None, reason: str) -> User:
    """Set or change a password. Changing one needs the current password. Other sessions are signed out."""
    if user.is_demo:
        raise ValidationFailed("This account cannot have a password.")
    had = has_password(user.password_hash)
    if reason == "change" and had and not (current_password and verify_password(current_password, user.password_hash)):
        raise ValidationFailed("Your current password is not correct.")
    check_password_rules(new_password, email=user.email, investigator_id=user.badge_id, full_name=user.full_name)
    if had and verify_password(new_password, user.password_hash):
        raise ValidationFailed("The new password is the same as the current one.")
    user.password_hash = hash_password(new_password)
    user.session_version += 1
    reset_failures(user)
    action, summary = {
        "change": ("user.password_changed" if had else "user.password_set", f"{user.full_name} {'changed' if had else 'set'} their password"),
        "reset": ("user.password_reset", f"{user.full_name} reset their password with an email code"),
    }[reason]
    audit.record(db, action=action, summary=summary, user=user)
    return user
