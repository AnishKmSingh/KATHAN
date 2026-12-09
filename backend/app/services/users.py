from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.config import get_settings
from app.core.errors import DomainError
from app.core.security import create_access_token, hash_password, verify_password
from app.db.base import utcnow
from app.models import User
from app.services import audit


class AuthError(DomainError):
    status_code = 401


def authenticate(db: Session, email: str, password: str) -> User:
    user = db.scalar(select(User).where(User.email == email.strip().lower()))
    if not user or not user.is_active or not verify_password(password, user.password_hash):
        raise AuthError("Incorrect email or password.")
    return user


def demo_user(db: Session) -> User:
    settings = get_settings()
    if not settings.demo_mode:
        raise AuthError("Demo login is disabled.")
    user = db.scalar(select(User).where(User.email == settings.demo_user_email.lower()))
    if not user:
        raise AuthError("Demo account has not been created yet. Restart the backend to run the seed.")
    return user


def start_session(db: Session, user: User, method: str) -> tuple[str, object]:
    user.last_login_at = utcnow()
    audit.record(db, action="user.login", summary=f"{user.full_name} signed in ({method})", user=user)
    db.commit()
    return create_access_token(user.id)


def ensure_demo_user(db: Session) -> User:
    settings = get_settings()
    email = settings.demo_user_email.lower()
    user = db.scalar(select(User).where(User.email == email))
    password = settings.demo_user_password.get_secret_value()
    if not password:
        raise RuntimeError("DEMO_USER_PASSWORD must be set in .env")
    if user is None:
        user = User(
            email=email,
            full_name="Inspector Meera Nair",
            role="Investigating Officer",
            badge_id="DEMO-4471",
            department="Digital Investigation Unit (demonstration account)",
            password_hash=hash_password(password),
            is_demo=True,
        )
        db.add(user)
    elif not verify_password(password, user.password_hash):
        user.password_hash = hash_password(password)  # keep in sync with .env
    db.flush()
    return user
