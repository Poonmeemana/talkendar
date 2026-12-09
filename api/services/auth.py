"""Single-password login with a signed, long-lived cookie.

Cookie value: "<user_id>.<expires_unix>.<sig>", sig = HMAC-SHA256(SESSION_SECRET, "<user_id>.<expires>.<session_key>").
- SESSION_SECRET (env) is separate from APP_PASSWORD; changing it logs everyone out.
- users.session_key (DB) is mixed in; rotate_session_key() logs out all devices without a redeploy.
"""
import base64
import hashlib
import hmac
import os
import secrets
import uuid
from datetime import datetime, timedelta, timezone

from sqlalchemy.orm import Session

from api.models import User
from api.services.owner import ensure_owner

COOKIE = "tk_session"
MAX_AGE = timedelta(days=90)
FREE_TRIES = 5
BASE_LOCK = timedelta(minutes=15)
MAX_LOCK = timedelta(hours=1)
MIN_PASSWORD, MIN_SECRET = 12, 32


def _password() -> str:
    return os.environ.get("APP_PASSWORD", "")


def _secret() -> bytes:
    return os.environ.get("SESSION_SECRET", "").encode()


def configured() -> bool:
    return len(_password()) >= MIN_PASSWORD and len(_secret()) >= MIN_SECRET


def password_ok(given: str) -> bool:
    # Hash both sides first so the comparison is constant-time regardless of length.
    a = hashlib.sha256(given.encode()).digest()
    b = hashlib.sha256(_password().encode()).digest()
    return hmac.compare_digest(a, b) and configured()


def get_owner(session: Session) -> User:
    return ensure_owner(session)


def _utc(dt: datetime | None) -> datetime | None:
    return dt.replace(tzinfo=timezone.utc) if dt is not None and dt.tzinfo is None else dt


def attempt_login(session: Session, given: str, now: datetime) -> tuple[str, datetime | None]:
    """Returns ("ok", None), ("wrong", locked_until_or_None) or ("locked", locked_until)."""
    user = get_owner(session)
    locked = _utc(user.locked_until)
    if locked and now < locked:
        return "locked", locked
    if password_ok(given):
        user.failed_logins, user.locked_until = 0, None
        session.flush()
        return "ok", None
    user.failed_logins = (user.failed_logins or 0) + 1
    until = None
    if user.failed_logins >= FREE_TRIES:
        until = now + min(BASE_LOCK * 2 ** (user.failed_logins - FREE_TRIES), MAX_LOCK)
        user.locked_until = until
    session.flush()
    return "wrong", until


def _sign(user_id: uuid.UUID, expires: int, session_key: str) -> str:
    mac = hmac.new(_secret(), f"{user_id}.{expires}.{session_key}".encode(), hashlib.sha256).digest()
    return base64.urlsafe_b64encode(mac).rstrip(b"=").decode()


def make_cookie(user: User, now: datetime) -> str:
    expires = int((now + MAX_AGE).timestamp())
    return f"{user.id}.{expires}.{_sign(user.id, expires, user.session_key)}"


def verify_cookie(session: Session, value: str | None, now: datetime) -> uuid.UUID | None:
    return check_cookie(session, value, now)[0]


def check_cookie(session: Session, value: str | None, now: datetime) -> tuple[uuid.UUID | None, str]:
    """(user_id, "ok") or (None, reason). Reasons contain no secrets."""
    if not configured():
        return None, "not_configured"
    if not value:
        return None, "no_cookie"
    try:
        uid_s, exp_s, sig = value.split(".")
        user_id, expires = uuid.UUID(uid_s), int(exp_s)
    except ValueError:
        return None, f"bad_format:{len(value)}chars:{value.count('.')}dots"
    if expires < now.timestamp():
        return None, "expired"
    user = session.get(User, user_id)
    if user is None:
        return None, "no_user"
    if not hmac.compare_digest(sig, _sign(user.id, expires, user.session_key)):
        return None, "bad_signature"
    return user.id, "ok"


def rotate_session_key(session: Session, user: User) -> None:
    user.session_key = secrets.token_hex(32)
    session.flush()
