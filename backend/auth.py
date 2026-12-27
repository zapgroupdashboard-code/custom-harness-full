"""Password hashing, server-side sessions, and request authentication."""

from __future__ import annotations

import hashlib
import logging
import secrets
from datetime import datetime, timedelta, timezone

import bcrypt
from fastapi import HTTPException, Request, Response, WebSocket
from starlette.requests import HTTPConnection

from backend.harness.config import (
    ALLOWED_ORIGINS,
    BCRYPT_ROUNDS,
    COOKIE_SECURE,
    LOGIN_LOCKOUT_MIN,
    LOGIN_MAX_FAILURES,
    PASSWORD_MIN_LENGTH,
    SESSION_ABSOLUTE_TIMEOUT_DAYS,
    SESSION_COOKIE_NAME,
    SESSION_IDLE_TIMEOUT_MIN,
)
from backend.harness.db import repo
from backend.harness.db.models import User


logger = logging.getLogger("harness.auth")

# Used when the username does not exist, so response time does not leak
# which accounts are real.
_DUMMY_HASH = bcrypt.hashpw(b"dummy-password-for-timing", bcrypt.gensalt(rounds=BCRYPT_ROUNDS))

# (username, ip) -> (failure_count, lockout_until)
_login_failures: dict[tuple[str, str], tuple[int, datetime | None]] = {}


def _utcnow() -> datetime:
    return datetime.now(timezone.utc)


def _as_utc(value: datetime) -> datetime:
    if value.tzinfo is None:
        return value.replace(tzinfo=timezone.utc)
    return value.astimezone(timezone.utc)


def hash_password(password: str) -> str:
    validate_password(password)
    return bcrypt.hashpw(
        password.encode("utf-8"), bcrypt.gensalt(rounds=BCRYPT_ROUNDS)
    ).decode("utf-8")


def verify_password(password: str, password_hash: str) -> bool:
    try:
        return bcrypt.checkpw(password.encode("utf-8"), password_hash.encode("utf-8"))
    except ValueError:
        return False


def validate_password(password: str) -> None:
    if len(password) < PASSWORD_MIN_LENGTH:
        raise HTTPException(
            status_code=400,
            detail=f"Password must be at least {PASSWORD_MIN_LENGTH} characters.",
        )
    if len(password.encode("utf-8")) > 72:
        raise HTTPException(
            status_code=400,
            detail="Password must be at most 72 bytes.",
        )


def hash_token(token: str) -> str:
    return hashlib.sha256(token.encode("utf-8")).hexdigest()


def client_ip(request: Request) -> str:
    if request.client and request.client.host:
        return request.client.host
    return "unknown"


def _lock_key(username: str, ip: str) -> tuple[str, str]:
    return (username.strip().lower(), ip)


def check_rate_limit(username: str, ip: str) -> None:
    key = _lock_key(username, ip)
    record = _login_failures.get(key)
    if not record:
        return
    _count, locked_until = record
    if locked_until and _utcnow() < locked_until:
        raise HTTPException(status_code=429, detail="Too many login attempts. Try again later.")
    if locked_until and _utcnow() >= locked_until:
        _login_failures.pop(key, None)


def record_login_failure(username: str, ip: str) -> None:
    key = _lock_key(username, ip)
    count, _locked = _login_failures.get(key, (0, None))
    count += 1
    locked_until = None
    if count >= LOGIN_MAX_FAILURES:
        locked_until = _utcnow() + timedelta(minutes=LOGIN_LOCKOUT_MIN)
        logger.warning("Login lockout for username=%s ip=%s", username.strip().lower(), ip)
    else:
        logger.warning("Failed login for username=%s ip=%s", username.strip().lower(), ip)
    _login_failures[key] = (count, locked_until)


def clear_login_failures(username: str, ip: str) -> None:
    _login_failures.pop(_lock_key(username, ip), None)


def set_session_cookie(response: Response, token: str) -> None:
    response.set_cookie(
        SESSION_COOKIE_NAME,
        token,
        httponly=True,
        secure=COOKIE_SECURE,
        samesite="strict",
        max_age=SESSION_ABSOLUTE_TIMEOUT_DAYS * 86400,
        path="/",
    )


def clear_session_cookie(response: Response) -> None:
    response.delete_cookie(SESSION_COOKIE_NAME, path="/")


def create_login_session(user: User, request: Request, response: Response) -> None:
    existing = request.cookies.get(SESSION_COOKIE_NAME)
    if existing:
        repo.delete_auth_session(hash_token(existing))

    token = secrets.token_urlsafe(32)
    expires_at = _utcnow() + timedelta(days=SESSION_ABSOLUTE_TIMEOUT_DAYS)
    repo.insert_auth_session(
        id_hash=hash_token(token),
        user_id=user.id,
        expires_at=expires_at,
        ip=client_ip(request),
        user_agent=request.headers.get("user-agent"),
    )
    set_session_cookie(response, token)


def authenticate_user(username: str, password: str) -> User | None:
    user = repo.get_user_by_username(username)
    password_bytes = password.encode("utf-8")
    if user is None:
        bcrypt.checkpw(password_bytes[:72], _DUMMY_HASH)
        return None
    if not user.is_active:
        bcrypt.checkpw(password_bytes[:72], _DUMMY_HASH)
        return None
    if not verify_password(password, user.password_hash):
        return None
    return user


def get_current_user(request: Request) -> User:
    return _signed_in_user(request, touch=True)


def get_websocket_user(websocket: WebSocket) -> User:
    """The Origin check in app.py does not cover WebSockets, so it is done here."""
    if websocket.headers.get("origin") not in ALLOWED_ORIGINS:
        raise HTTPException(status_code=403, detail="Invalid origin")
    return _signed_in_user(websocket, touch=True)


def get_presence_user(request: Request) -> User:
    """Like get_current_user, but an open page alone does not postpone the idle logout."""
    return _signed_in_user(request, touch=False)


def _signed_in_user(request: HTTPConnection, *, touch: bool) -> User:
    token = request.cookies.get(SESSION_COOKIE_NAME)
    if not token:
        raise HTTPException(status_code=401, detail="Not authenticated")

    row = repo.get_auth_session(hash_token(token))
    if row is None:
        raise HTTPException(status_code=401, detail="Not authenticated")

    now = _utcnow()
    expired = now >= _as_utc(row.expires_at)
    idle = now - _as_utc(row.last_seen_at) > timedelta(minutes=SESSION_IDLE_TIMEOUT_MIN)
    user = row.user
    inactive = user is None or not user.is_active
    stale_password = (
        user is not None
        and _as_utc(row.created_at) < _as_utc(user.password_changed_at)
    )
    if expired or idle or inactive or stale_password:
        repo.delete_auth_session(row.id_hash)
        raise HTTPException(status_code=401, detail="Not authenticated")

    if touch and now - _as_utc(row.last_seen_at) >= timedelta(minutes=1):
        repo.touch_auth_session(row.id_hash)
    return user


def logout_current(request: Request, response: Response) -> None:
    token = request.cookies.get(SESSION_COOKIE_NAME)
    if token:
        repo.delete_auth_session(hash_token(token))
    clear_session_cookie(response)
