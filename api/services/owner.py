"""Single-user mode: every row belongs to the owner from OWNER_USER_ID."""
import os
import uuid

from sqlalchemy.orm import Session

from api.models import User


def owner_id() -> uuid.UUID:
    return uuid.UUID(os.environ.get("OWNER_USER_ID", "00000000-0000-0000-0000-000000000001"))


def ensure_owner(session: Session, user_id: uuid.UUID | None = None) -> User:
    """Create the owner row if it is missing. Safe to call many times."""
    uid = user_id or owner_id()
    user = session.get(User, uid)
    if user is None:
        user = User(id=uid, timezone=os.environ.get("TIMEZONE", "Asia/Bangkok"))
        session.add(user)
        session.flush()
    return user


def user_tz(session: Session, user_id: uuid.UUID) -> str:
    user = session.get(User, user_id)
    return user.timezone if user else os.environ.get("TIMEZONE", "Asia/Bangkok")
