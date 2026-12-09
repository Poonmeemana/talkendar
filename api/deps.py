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
