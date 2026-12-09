from fastapi import APIRouter

from app.api.deps import DB, CurrentUser
from app.schemas.auth import LoginRequest, TokenResponse, UserOut
from app.schemas.common import Message
from app.services import audit, users

router = APIRouter(prefix="/auth", tags=["auth"])


def _token_response(db, user, method: str) -> TokenResponse:  # noqa: ANN001
    token, expires = users.start_session(db, user, method)
    return TokenResponse(access_token=token, expires_at=expires, user=UserOut.model_validate(user))  # type: ignore[arg-type]


@router.post("/login", response_model=TokenResponse)
def login(data: LoginRequest, db: DB) -> TokenResponse:
    return _token_response(db, users.authenticate(db, data.email, data.password), "password")


@router.post("/demo", response_model=TokenResponse)
def demo_login(db: DB) -> TokenResponse:
    """One-click demo investigator session (only when DEMO_MODE=true)."""
    return _token_response(db, users.demo_user(db), "demo account")


@router.get("/me", response_model=UserOut)
def me(user: CurrentUser) -> UserOut:
    return UserOut.model_validate(user)


@router.post("/logout", response_model=Message)
def logout(db: DB, user: CurrentUser) -> Message:
    audit.record(db, action="user.logout", summary=f"{user.full_name} signed out", user=user)
    db.commit()
    return Message(message="Signed out.")
