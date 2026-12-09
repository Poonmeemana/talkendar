import uuid
from datetime import datetime, timedelta, timezone

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine, select
from sqlalchemy.orm import Session, sessionmaker
from sqlalchemy.pool import StaticPool

from api.index import app
from api.models import Base, User
from api.services import auth

OWNER = uuid.UUID("00000000-0000-0000-0000-000000000001")
PASSWORD = "correct horse battery staple 42"
SECRET = "s" * 48
UTC = timezone.utc
T0 = datetime(2026, 12, 9, 3, 0, tzinfo=UTC)


@pytest.fixture
def db(monkeypatch):
    monkeypatch.setenv("APP_PASSWORD", PASSWORD)
    monkeypatch.setenv("SESSION_SECRET", SECRET)
    monkeypatch.setenv("OWNER_USER_ID", str(OWNER))
    engine = create_engine("sqlite://", connect_args={"check_same_thread": False}, poolclass=StaticPool)
    Base.metadata.create_all(engine)
    maker = sessionmaker(engine, expire_on_commit=False)
    app.state.sessionmaker = maker
    yield maker
    app.state.sessionmaker = None


@pytest.fixture
def client(db):
    # base_url https so the Secure cookie is sent back by the test client
    return TestClient(app, base_url="https://testserver")


def login(client, password=PASSWORD):
    return client.post("/api/auth/login", json={"password": password})


# ---------- password check ----------

def test_password_ok_uses_constant_time_compare(monkeypatch):
    monkeypatch.setenv("APP_PASSWORD", PASSWORD)
    monkeypatch.setenv("SESSION_SECRET", SECRET)
    calls = []
    real = auth.hmac.compare_digest
    monkeypatch.setattr(auth.hmac, "compare_digest", lambda a, b: calls.append(1) or real(a, b))
    assert auth.password_ok(PASSWORD) is True
    assert auth.password_ok("wrong") is False
    assert len(calls) == 2


@pytest.mark.parametrize("pw, secret", [("", SECRET), ("short", SECRET), (PASSWORD, ""), (PASSWORD, "too-short")])
def test_weak_or_missing_config_is_not_configured(monkeypatch, pw, secret):
    monkeypatch.setenv("APP_PASSWORD", pw)
    monkeypatch.setenv("SESSION_SECRET", secret)
    assert auth.configured() is False


# ---------- cookie ----------

def test_cookie_round_trip_and_expiry(db):
    with db() as s:
        user = auth.get_owner(s)
        value = auth.make_cookie(user, now=T0)
        assert auth.verify_cookie(s, value, now=T0 + timedelta(days=89)) == user.id
        assert auth.verify_cookie(s, value, now=T0 + timedelta(days=91)) is None


@pytest.mark.parametrize("mangle", [
    lambda v: v[:-2] + ("AA" if not v.endswith("AA") else "BB"),  # bad signature
    lambda v: v.replace(v.split(".")[1], str(int(v.split(".")[1]) + 10**6)),  # extended expiry
    lambda v: str(uuid.uuid4()) + v[v.index("."):],  # other user id
    lambda v: "garbage",
    lambda v: "",
])
def test_tampered_cookie_rejected(db, mangle):
    with db() as s:
        value = auth.make_cookie(auth.get_owner(s), now=T0)
        assert auth.verify_cookie(s, mangle(value), now=T0) is None


def test_cookie_signed_with_secret_not_password(db, monkeypatch):
    with db() as s:
        value = auth.make_cookie(auth.get_owner(s), now=T0)
        monkeypatch.setenv("SESSION_SECRET", "t" * 48)  # rotating the env secret also logs everyone out
        assert auth.verify_cookie(s, value, now=T0) is None


def test_rotate_session_key_invalidates_old_cookies(db):
    with db() as s:
        user = auth.get_owner(s)
        old = auth.make_cookie(user, now=T0)
        auth.rotate_session_key(s, user)
        assert auth.verify_cookie(s, old, now=T0) is None
        assert auth.verify_cookie(s, auth.make_cookie(user, now=T0), now=T0) == user.id


# ---------- lockout ----------

def test_lockout_after_five_failures_then_escalates(db):
    with db() as s:
        user = auth.get_owner(s)
        for i in range(4):
            assert auth.attempt_login(s, "wrong", now=T0) == ("wrong", None)
        status, until = auth.attempt_login(s, "wrong", now=T0)  # 5th failure locks
        assert (status, until) == ("wrong", T0 + timedelta(minutes=15))
        # while locked, even the right password is refused without being checked
        assert auth.attempt_login(s, PASSWORD, now=T0 + timedelta(minutes=1))[0] == "locked"
        # after the lock, one more failure locks for longer (30 min), capped at 60
        later = T0 + timedelta(minutes=16)
        assert auth.attempt_login(s, "wrong", now=later) == ("wrong", later + timedelta(minutes=30))
        assert user.failed_logins == 6


def test_lockout_capped_at_one_hour(db):
    with db() as s:
        user = auth.get_owner(s)
        user.failed_logins = 20
        assert auth.attempt_login(s, "wrong", now=T0) == ("wrong", T0 + timedelta(hours=1))


def test_success_resets_failures(db):
    with db() as s:
        user = auth.get_owner(s)
        for _ in range(3):
            auth.attempt_login(s, "wrong", now=T0)
        assert auth.attempt_login(s, PASSWORD, now=T0) == ("ok", None)
        assert user.failed_logins == 0 and user.locked_until is None


# ---------- HTTP ----------

def test_health_is_public(client):
    assert client.get("/api/health").json() == {"ok": True}


@pytest.mark.parametrize("path", ["/api/auth/check", "/api/docs", "/api/openapi.json", "/api/anything"])
def test_api_requires_login(client, path):
    r = client.get(path)
    assert r.status_code == 401
    assert r.json() == {"detail": "Not logged in"}


def test_login_sets_secure_cookie_and_unlocks_api(client):
    r = login(client)
    assert r.status_code == 200
    cookie = r.headers["set-cookie"]
    for flag in ["tk_session=", "HttpOnly", "Secure", "SameSite=lax", "Max-Age=7776000", "Path=/"]:
        assert flag.lower() in cookie.lower(), flag
    assert PASSWORD not in cookie
    assert client.get("/api/auth/check").status_code == 204
    assert client.get("/api/docs").status_code == 200


def test_wrong_password_401_then_429_with_retry_after(client):
    for _ in range(4):
        assert login(client, "nope").status_code == 401
    assert login(client, "nope").status_code == 401  # 5th: locks
    r = login(client)
    assert r.status_code == 429
    assert int(r.headers["retry-after"]) > 0


def test_logout_clears_cookie(client):
    login(client)
    r = client.post("/api/auth/logout")
    assert r.status_code == 204
    assert client.get("/api/auth/check").status_code == 401


def test_logout_all_devices(client, db):
    login(client)
    other = TestClient(app, base_url="https://testserver")
    login(other)
    assert client.post("/api/auth/logout-all").status_code == 204
    assert other.get("/api/auth/check").status_code == 401
    assert client.get("/api/auth/check").status_code == 401


def test_logout_all_requires_login(client):
    assert client.post("/api/auth/logout-all").status_code == 401


def test_not_configured_refuses_everything(client, monkeypatch):
    monkeypatch.setenv("APP_PASSWORD", "")
    assert login(client).status_code == 503
    assert client.get("/api/auth/check").status_code == 401


def test_login_creates_owner_with_session_key(client, db):
    login(client)
    with db() as s:
        user = s.scalars(select(User)).one()
        assert user.id == OWNER and len(user.session_key) >= 32
