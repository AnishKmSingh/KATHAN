from sqlalchemy import delete, select
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.orm import Session

from app.core.security import SessionToken, create_access_token
from app.db.base import utcnow
from app.models import RevokedSession, User
from app.services import audit

# Owner of the synthetic demonstration case. It has no password and cannot sign in.
SEED_ACCOUNT_EMAIL = "investigator@kathan.demo"
SEED_ACCOUNT_NAME = "KATHAN demo data (synthetic)"


def start_session(db: Session, user: User, method: str) -> tuple[str, object]:
    user.last_login_at = utcnow()
    audit.record(db, action="user.login", summary=f"{user.full_name} signed in ({method})", user=user)
    db.commit()
    return create_access_token(user.id, user.session_version)


def end_session(db: Session, user: User, token: SessionToken) -> None:
    """Sign out on the server: this token stops working now. Other devices stay signed in."""
    db.execute(delete(RevokedSession).where(RevokedSession.expires_at < utcnow()))  # expired tokens fail by themselves
    db.execute(insert(RevokedSession).values(id=token.session_id, expires_at=token.expires_at).on_conflict_do_nothing())
    audit.record(db, action="user.logout", summary=f"{user.full_name} signed out", user=user)
    db.commit()


def ensure_seed_account(db: Session) -> User:
    user = db.scalar(select(User).where(User.email == SEED_ACCOUNT_EMAIL))
    if user is None:
        user = User(email=SEED_ACCOUNT_EMAIL, full_name=SEED_ACCOUNT_NAME, role="System", is_demo=True)
        db.add(user)
    # Older versions had a demo login with a password; make sure it can no longer be used.
    user.password_hash = "!"
    user.full_name = SEED_ACCOUNT_NAME
    user.role = "System"
    user.badge_id = None
    user.department = "Synthetic demonstration data"
    db.flush()
    return user
