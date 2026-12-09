import uuid
from datetime import date, datetime, timezone
from pathlib import Path

import pytest
from alembic import command
from alembic.autogenerate import compare_metadata
from alembic.config import Config
from alembic.migration import MigrationContext
from sqlalchemy import create_engine, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session
from sqlalchemy.pool import NullPool

from api.db import app_database_url, database_url, make_engine
from api.models import Base, Calendar, Event, User
from api.services.owner import ensure_owner

ROOT = Path(__file__).resolve().parents[1]
OWNER = uuid.UUID("00000000-0000-0000-0000-000000000001")
UTC = timezone.utc


@pytest.fixture
def session():
    engine = create_engine("sqlite://")
    Base.metadata.create_all(engine)
    with Session(engine) as s:
        yield s


@pytest.fixture
def owner(session):
    user = User(id=OWNER)
    session.add(user)
    session.flush()
    return user


def timed_event(user_id, **kw):
    return Event(
        user_id=user_id, kind="event", title="meeting", all_day=False,
        start_at=datetime(2026, 12, 23, 7, tzinfo=UTC), end_at=datetime(2026, 12, 23, 8, tzinfo=UTC), **kw,
    )


# ---------- multi-user readiness ----------

def test_every_table_except_users_has_user_id():
    for name, table in Base.metadata.tables.items():
        if name != "users":
            assert "user_id" in table.c, f"{name} has no user_id"
            assert table.c.user_id.nullable is False, f"{name}.user_id is nullable"


# ---------- events ----------

def test_timed_event_round_trip(session, owner):
    session.add(timed_event(owner.id, rrule="FREQ=WEEKLY;BYDAY=MO,WE"))
    session.flush()
    e = session.scalars(select(Event)).one()
    assert (e.title, e.all_day, e.rrule, e.timezone) == ("meeting", False, "FREQ=WEEKLY;BYDAY=MO,WE", "Asia/Bangkok")
    assert e.start_at.replace(tzinfo=UTC) == datetime(2026, 12, 23, 7, tzinfo=UTC)


def test_all_day_event_stores_dates(session, owner):
    session.add(Event(user_id=owner.id, kind="event", title="trip", all_day=True,
                      start_date=date(2026, 12, 23), end_date=date(2026, 12, 24)))
    session.flush()
    e = session.scalars(select(Event)).one()
    assert (e.start_date, e.end_date, e.start_at) == (date(2026, 12, 23), date(2026, 12, 24), None)


def test_task_with_due_date_and_priority(session, owner):
    session.add(Event(user_id=owner.id, kind="task", title="pay rent", due_date=date(2026, 12, 11), priority="high"))
    session.flush()
    t = session.scalars(select(Event)).one()
    assert (t.kind, t.due_date, t.priority, t.start_at, t.start_date) == ("task", date(2026, 12, 11), "high", None, None)


@pytest.mark.parametrize("bad", [
    dict(kind="event", all_day=False),  # timed event without times
    dict(kind="event", all_day=True, start_date=date(2026, 12, 23)),  # all-day without end
    dict(kind="event", all_day=True, start_date=date(2026, 12, 23), end_date=date(2026, 12, 24),
         start_at=datetime(2026, 12, 23, 7, tzinfo=UTC)),  # mixed all-day and timed
    dict(kind="task", start_at=datetime(2026, 12, 23, 7, tzinfo=UTC)),  # task with a start time
    dict(kind="note", start_date=date(2026, 12, 23), end_date=date(2026, 12, 24), all_day=True),  # unknown kind
    dict(kind="task", priority="urgent"),  # unknown priority
])
def test_invalid_rows_are_rejected(session, owner, bad):
    session.add(Event(user_id=owner.id, title="x", **bad))
    with pytest.raises(IntegrityError):
        session.flush()


def test_icloud_uid_unique_per_user(session, owner):
    other = User(id=uuid.uuid4())
    session.add(other)
    session.add_all([timed_event(owner.id, icloud_uid="abc"), timed_event(other.id, icloud_uid="abc")])
    session.flush()  # same UID for two users is fine
    session.add(timed_event(owner.id, icloud_uid="abc"))
    with pytest.raises(IntegrityError):
        session.flush()


def test_event_belongs_to_calendar(session, owner):
    cal = Calendar(user_id=owner.id, name="Home", icloud_url="https://caldav.icloud.com/1/calendars/home/")
    session.add(cal)
    session.flush()
    session.add(timed_event(owner.id, calendar_id=cal.id))
    session.flush()
    assert session.scalars(select(Event)).one().calendar_id == cal.id


# ---------- owner seed ----------

def test_ensure_owner_is_idempotent(session):
    ensure_owner(session, OWNER)
    ensure_owner(session, OWNER)
    users = session.scalars(select(User)).all()
    assert [u.id for u in users] == [OWNER]
    assert users[0].timezone == "Asia/Bangkok"


# ---------- connection ----------

@pytest.mark.parametrize("raw", [
    "postgresql://u:p@ep-x-pooler.ap-southeast-1.aws.neon.tech/neondb?sslmode=require",
    "postgres://u:p@ep-x-pooler.ap-southeast-1.aws.neon.tech/neondb?sslmode=require",
])
def test_database_url_uses_psycopg_driver(raw):
    assert database_url(raw).startswith("postgresql+psycopg://u:p@ep-x-pooler")


def test_database_url_required():
    with pytest.raises(RuntimeError, match="DATABASE_URL"):
        database_url("")


def test_postgres_engine_has_no_pool():
    # Serverless: each request opens and closes its own connection (Neon's pooler does the pooling).
    engine = make_engine("postgresql://u:p@localhost/db")
    assert isinstance(engine.pool, NullPool)


# ---------- migrations ----------

def test_migrations_match_models(tmp_path):
    url = f"sqlite:///{(tmp_path / 'm.db').as_posix()}"
    cfg = Config(str(ROOT / "alembic.ini"))
    cfg.set_main_option("script_location", str(ROOT / "alembic"))
    cfg.set_main_option("sqlalchemy.url", url)
    command.upgrade(cfg, "head")
    with create_engine(url).connect() as conn:
        diff = compare_metadata(MigrationContext.configure(conn), Base.metadata)
    assert diff == []


def test_app_prefers_pooled_url(monkeypatch):
    monkeypatch.setenv("DATABASE_URL", "postgresql://u:p@ep-x.neon.tech/db")
    monkeypatch.setenv("DATABASE_URL_POOLED", "postgresql://u:p@ep-x-pooler.neon.tech/db")
    assert app_database_url() == "postgresql+psycopg://u:p@ep-x-pooler.neon.tech/db"


def test_app_falls_back_to_direct_url(monkeypatch):
    monkeypatch.setenv("DATABASE_URL", "postgresql://u:p@ep-x.neon.tech/db")
    monkeypatch.delenv("DATABASE_URL_POOLED", raising=False)
    assert app_database_url() == "postgresql+psycopg://u:p@ep-x.neon.tech/db"


def test_migration_0002_gives_existing_users_their_own_session_key(tmp_path):
    url = f"sqlite:///{(tmp_path / 'm2.db').as_posix()}"
    cfg = Config(str(ROOT / "alembic.ini"))
    cfg.set_main_option("script_location", str(ROOT / "alembic"))
    cfg.set_main_option("sqlalchemy.url", url)
    command.upgrade(cfg, "0001")
    engine = create_engine(url)
    from sqlalchemy import text
    with engine.begin() as conn:
        for uid in (OWNER, uuid.uuid4()):
            conn.execute(text("INSERT INTO users (id, timezone) VALUES (:id, 'Asia/Bangkok')"), {"id": uid.hex})
    command.upgrade(cfg, "head")
    with engine.connect() as conn:
        keys = [r[0] for r in conn.execute(text("SELECT session_key FROM users"))]
        failed = [r[0] for r in conn.execute(text("SELECT failed_logins FROM users"))]
    assert len(keys) == 2 and all(len(k) == 64 for k in keys) and keys[0] != keys[1]
    assert failed == [0, 0]
