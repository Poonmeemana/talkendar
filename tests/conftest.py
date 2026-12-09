import uuid

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

from api.index import app
from api.models import Base

OWNER = uuid.UUID("00000000-0000-0000-0000-000000000001")
PASSWORD = "correct horse battery staple 42"
SECRET = "s" * 48


@pytest.fixture
def db(monkeypatch):
    monkeypatch.setenv("APP_PASSWORD", PASSWORD)
    monkeypatch.setenv("SESSION_SECRET", SECRET)
    monkeypatch.setenv("OWNER_USER_ID", str(OWNER))
    monkeypatch.delenv("ICLOUD_USERNAME", raising=False)  # tests must never reach the real iCloud
    monkeypatch.delenv("ICLOUD_APP_PASSWORD", raising=False)
    monkeypatch.delenv("GEMINI_API_KEY", raising=False)  # tests must never reach the real Gemini
    engine = create_engine("sqlite://", connect_args={"check_same_thread": False}, poolclass=StaticPool)
    Base.metadata.create_all(engine)
    maker = sessionmaker(engine, expire_on_commit=False)
    app.state.sessionmaker = maker
    yield maker
    app.state.sessionmaker = None


@pytest.fixture
def client(db):
    # https base_url so the Secure cookie is sent back
    return TestClient(app, base_url="https://testserver")


@pytest.fixture
def authed(client):
    assert client.post("/api/auth/login", json={"password": PASSWORD}).status_code == 200
    return client
