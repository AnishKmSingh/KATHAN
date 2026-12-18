"""Shared FastAPI dependencies: database session and the signed-in investigator."""

from typing import Annotated

from fastapi import Depends, HTTPException, status
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from sqlalchemy.orm import Session

from app.core.security import SessionToken, TokenError, decode_access_token
from app.db.session import get_db
from app.models import Case, RevokedSession, User
from app.services import access

_bearer = HTTPBearer(auto_error=False)

DB = Annotated[Session, Depends(get_db)]


def get_session_token(
    db: DB, credentials: Annotated[HTTPAuthorizationCredentials | None, Depends(_bearer)]
) -> SessionToken:
    if credentials is None:
        raise HTTPException(status.HTTP_401_UNAUTHORIZED, "Not signed in.", headers={"WWW-Authenticate": "Bearer"})
    try:
        token = decode_access_token(credentials.credentials)
    except TokenError as exc:
        raise HTTPException(status.HTTP_401_UNAUTHORIZED, "Session expired or invalid. Please sign in again.") from exc
    if db.get(RevokedSession, token.session_id):
        raise HTTPException(status.HTTP_401_UNAUTHORIZED, "You signed out of this session. Please sign in again.")
    return token


CurrentSession = Annotated[SessionToken, Depends(get_session_token)]


def get_current_user(db: DB, token: CurrentSession) -> User:
    user = db.get(User, token.user_id)
    if not user or not user.is_active:
        raise HTTPException(status.HTTP_401_UNAUTHORIZED, "Account not found or disabled.")
    if token.version != user.session_version:
        raise HTTPException(status.HTTP_401_UNAUTHORIZED, "Your password was changed. Please sign in again.")
    return user


CurrentUser = Annotated[User, Depends(get_current_user)]


def _case_dep(role: str, allow_archived: bool = False):  # noqa: ANN202
    def dep(case_id: str, db: DB, user: CurrentUser) -> Case:
        return access.require(db, user, case_id, role, allow_archived=allow_archived)

    return Depends(dep)


# The case in the URL, if the signed-in investigator has at least this role in it.
ViewCase = Annotated[Case, _case_dep("viewer")]
AnalystCase = Annotated[Case, _case_dep("analyst")]
EditorCase = Annotated[Case, _case_dep("editor")]
ArchivableCase = Annotated[Case, _case_dep("editor", allow_archived=True)]  # archive, restore, place a hold
OwnedCase = Annotated[Case, _case_dep("owner")]
