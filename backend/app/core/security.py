"""Password hashing and signed session tokens.

Passwords use PBKDF2-HMAC-SHA256 from the Python standard library.
Sessions are short-lived JWTs signed with SECRET_KEY. This is deliberately
simple for the hackathon MVP; it can be replaced by an identity provider later.
"""

import base64
import hashlib
import hmac
import secrets
import uuid
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta

import jwt

from app.core.config import get_settings

_ALGORITHM = "HS256"
_PBKDF2_ITERATIONS = 390_000


class TokenError(Exception):
    pass


@dataclass(frozen=True)
class SessionToken:
    user_id: str
    session_id: str
    expires_at: datetime


def hash_password(password: str) -> str:
    salt = secrets.token_bytes(16)
    digest = hashlib.pbkdf2_hmac("sha256", password.encode(), salt, _PBKDF2_ITERATIONS)
    return "pbkdf2_sha256${}${}${}".format(
        _PBKDF2_ITERATIONS, base64.b64encode(salt).decode(), base64.b64encode(digest).decode()
    )


def verify_password(password: str, stored: str) -> bool:
    try:
        scheme, iterations, salt_b64, digest_b64 = stored.split("$")
    except ValueError:
        return False
    if scheme != "pbkdf2_sha256":
        return False
    digest = hashlib.pbkdf2_hmac("sha256", password.encode(), base64.b64decode(salt_b64), int(iterations))
    return hmac.compare_digest(digest, base64.b64decode(digest_b64))


def _secret() -> str:
    secret = get_settings().secret_key.get_secret_value()
    if len(secret) < 32:
        raise RuntimeError("SECRET_KEY must be set in .env (at least 32 characters).")
    return secret


def create_access_token(user_id: str) -> tuple[str, datetime]:
    settings = get_settings()
    expires = datetime.now(UTC) + timedelta(minutes=settings.access_token_minutes)
    token = jwt.encode({"sub": user_id, "jti": str(uuid.uuid4()), "exp": expires}, _secret(), algorithm=_ALGORITHM)
    return token, expires


def decode_access_token(token: str) -> SessionToken:
    try:
        payload = jwt.decode(token, _secret(), algorithms=[_ALGORITHM], options={"require": ["sub", "jti", "exp"]})
    except jwt.PyJWTError as exc:
        raise TokenError(str(exc)) from exc
    return SessionToken(payload["sub"], payload["jti"], datetime.fromtimestamp(payload["exp"], UTC))
