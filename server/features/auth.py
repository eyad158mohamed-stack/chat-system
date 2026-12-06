"""Registration, login, bearer-token lookup, and user directory routes."""

from __future__ import annotations

import hashlib
import hmac
import re
import secrets
from collections.abc import Callable, Iterable

from fastapi import APIRouter, Depends, Header, HTTPException, status
from pydantic import BaseModel, Field

from server.storage import db

router = APIRouter()

_PBKDF2_ITERATIONS = 600_000
_USERNAME_RE = re.compile(r"^[A-Za-z0-9_.-]{1,32}$")
_online_users_provider: Callable[[], Iterable[str]] = lambda: ()


class Credentials(BaseModel):
    user: str
    password: str = Field(alias="pass")


def set_online_users_provider(provider: Callable[[], Iterable[str]]) -> None:
    """Let the core server connect its connection manager to GET /api/users."""
    global _online_users_provider
    _online_users_provider = provider


def _normalize_user(user: str) -> str:
    username = user.strip()
    if not _USERNAME_RE.fullmatch(username):
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail="Username must be 1-32 letters, numbers, dots, underscores, or hyphens.",
        )
    return username


async def user_from_token(token: str) -> str | None:
    """Return the username for a stored token, or None when it is invalid."""
    await db.init_db()
    return await db.user_for_token(token)


async def current_user(authorization: str | None = Header(default=None)) -> str:
    """FastAPI dependency requiring ``Authorization: Bearer <token>``."""
    if not authorization:
        raise HTTPException(status_code=401, detail="Bearer token required")
    scheme, separator, token = authorization.partition(" ")
    if not separator or scheme.lower() != "bearer" or not token.strip():
        raise HTTPException(status_code=401, detail="Invalid bearer authorization header")
    username = await user_from_token(token.strip())
    if username is None:
        raise HTTPException(status_code=401, detail="Invalid or expired token")
    return username


@router.post("/api/register", status_code=status.HTTP_201_CREATED)
async def register(credentials: Credentials) -> dict[str, object]:
    await db.init_db()
    username = _normalize_user(credentials.user)
    if not credentials.password or len(credentials.password) > 1024:
        raise HTTPException(status_code=422, detail="Password must not be empty or over 1024 characters")

    salt = secrets.token_bytes(16)
    password_hash = hashlib.pbkdf2_hmac(
        "sha256", credentials.password.encode("utf-8"), salt, _PBKDF2_ITERATIONS
    )
    created = await db.create_user(username, password_hash, salt)
    if not created:
        raise HTTPException(status_code=409, detail="Username is already registered")
    return {"ok": True, "user": username}


@router.post("/api/login")
async def login(credentials: Credentials) -> dict[str, str]:
    await db.init_db()
    username = _normalize_user(credentials.user)
    record = await db.password_record(username)
    if record is None:
        raise HTTPException(status_code=401, detail="Invalid username or password")
    expected_hash, salt = record
    actual_hash = hashlib.pbkdf2_hmac(
        "sha256", credentials.password.encode("utf-8"), salt, _PBKDF2_ITERATIONS
    )
    if not hmac.compare_digest(actual_hash, expected_hash):
        raise HTTPException(status_code=401, detail="Invalid username or password")

    token = secrets.token_urlsafe(32)
    await db.create_token(token, username)
    return {"token": token}


@router.get("/api/users")
async def list_users(_: str = Depends(current_user)) -> list[dict[str, object]]:
    await db.init_db()
    online = set(_online_users_provider())
    return [
        {"name": username, "online": username in online}
        for username in await db.users()
    ]
