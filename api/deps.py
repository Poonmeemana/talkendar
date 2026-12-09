"""Request dependencies shared by routers."""
import uuid
from collections.abc import Iterator

from fastapi import Request
from sqlalchemy.orm import Session

from api.db import default_sessionmaker


def get_session(request: Request) -> Iterator[Session]:
    maker = request.app.state.sessionmaker or default_sessionmaker()
    with maker() as session:
        yield session


def current_user_id(request: Request) -> uuid.UUID:
    """Set by the login middleware in api/index.py for every protected request."""
    return request.state.user_id


def cloud_for(request: Request, base_url: str):
    """iCloud client for a host, or None when not configured. Tests set app.state.icloud to a fake factory."""
    factory = getattr(request.app.state, "icloud", None)
    if factory is not None:
        return factory(base_url)
    from api.services import caldav_sync

    return caldav_sync.ICloud(base_url) if caldav_sync.credentials() else None
