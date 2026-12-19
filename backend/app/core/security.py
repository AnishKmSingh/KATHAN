"""Password hashing and signed session tokens.

Passwords use PBKDF2-HMAC-SHA256 from the Python standard library.
(OWASP's recommended 600,000 iterations; older hashes keep their own count).
Sessions are short-lived JWTs signed with SECRET_KEY.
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
_PBKDF2_ITERATIONS = 600_000
NO_PASSWORD = "!"  # stored instead of a hash: the account has no password


class TokenError(Exception):
    pass


@dataclass(frozen=True)
class SessionToken:
    user_id: str
    session_id: str
    expires_at: datetime
    version: int = 0  # the account's session_version when the token was made (0 in older tokens)


def hash_password(password: str) -> str:
    salt = secrets.token_bytes(16)
    digest = hashlib.pbkdf2_hmac("sha256", password.encode(), salt, _PBKDF2_ITERATIONS)
    return "pbkdf2_sha256${}${}${}".format(
        _PBKDF2_ITERATIONS, base64.b64encode(salt).decode(), base64.b64encode(digest).decode()
    )


def has_password(stored: str | None) -> bool:
    return bool(stored) and stored.startswith("pbkdf2_sha256$")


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


def create_access_token(user_id: str, version: int = 0) -> tuple[str, datetime]:
    settings = get_settings()
    expires = datetime.now(UTC) + timedelta(minutes=settings.access_token_minutes)
    token = jwt.encode({"sub": user_id, "jti": str(uuid.uuid4()), "ver": version, "exp": expires}, _secret(), algorithm=_ALGORITHM)
    return token, expires


def decode_access_token(token: str) -> SessionToken:
    try:
        payload = jwt.decode(token, _secret(), algorithms=[_ALGORITHM], options={"require": ["sub", "jti", "exp"]})
    except jwt.PyJWTError as exc:
        raise TokenError(str(exc)) from exc
    if "typ" in payload:  # a media link is not a sign-in token
        raise TokenError("Not a session token.")
    version = payload.get("ver", 0)
    return SessionToken(payload["sub"], payload["jti"], datetime.fromtimestamp(payload["exp"], UTC), version if isinstance(version, int) else -1)


# ---- video playback links ----------------------------------------------------
# A <video> element cannot send the Authorization header, so the player gets a short-lived
# link token instead. It names one evidence item, one investigator and their sign-in session;
# the server still checks case access, sign-out and password changes on every request.


@dataclass(frozen=True)
class MediaToken:
    user_id: str
    item_id: str
    session_id: str
    version: int


def create_media_token(user_id: str, item_id: str, session_id: str, version: int) -> tuple[str, datetime]:
    expires = datetime.now(UTC) + timedelta(minutes=get_settings().media_link_minutes)
    payload = {"typ": "media", "sub": user_id, "item": item_id, "sid": session_id, "ver": version, "exp": expires}
    return jwt.encode(payload, _secret(), algorithm=_ALGORITHM), expires


def decode_media_token(token: str, item_id: str) -> MediaToken:
    try:
        payload = jwt.decode(
            token, _secret(), algorithms=[_ALGORITHM], options={"require": ["typ", "sub", "item", "sid", "exp"]}
        )
    except jwt.PyJWTError as exc:
        raise TokenError(str(exc)) from exc
    if payload["typ"] != "media" or payload["item"] != item_id:
        raise TokenError("This link is for another file.")
    version = payload.get("ver", 0)
    return MediaToken(payload["sub"], payload["item"], payload["sid"], version if isinstance(version, int) else -1)


# ---- permanent deletion ------------------------------------------------------
# Proof that the investigator entered their password moments ago, for one case and one session.
# It is needed for the final confirmation and is useless for anything else.


def create_deletion_token(user_id: str, case_id: str, session_id: str, version: int, mistake_note: str = "") -> tuple[str, datetime]:
    expires = datetime.now(UTC) + timedelta(minutes=get_settings().deletion_confirm_minutes)
    payload = {"typ": "case_delete", "sub": user_id, "case": case_id, "sid": session_id, "ver": version, "note": mistake_note, "exp": expires}
    return jwt.encode(payload, _secret(), algorithm=_ALGORITHM), expires


def check_deletion_token(token: str, user_id: str, case_id: str, session_id: str, version: int) -> str:
    """Raises unless the token fits. Returns why the case was created by mistake, or "" for an ordinary deletion."""
    try:
        payload = jwt.decode(
            token, _secret(), algorithms=[_ALGORITHM], options={"require": ["typ", "sub", "case", "sid", "ver", "exp"]}
        )
    except jwt.PyJWTError as exc:
        raise TokenError(str(exc)) from exc
    if [payload[k] for k in ("typ", "sub", "case", "sid", "ver")] != ["case_delete", user_id, case_id, session_id, version]:
        raise TokenError("This confirmation is for something else.")
    return str(payload.get("note", ""))
