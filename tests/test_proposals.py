"""Proposals: the assistant suggests changes; nothing is written until the owner confirms in the browser."""
import json
import uuid
from datetime import date, datetime, timedelta, timezone

import pytest
from sqlalchemy import select

from api.models import Calendar, Event, User
from api.services import agent
from api.services import agent_tools as tools
from tests.conftest import OWNER
from tests.test_agent import NOW, FakeModel, call, text

UTC = timezone.utc
TODAY = date(2026, 12, 9)


def bkk(m, d, h, mi=0):
    return datetime(2026, m, d, h, mi, tzinfo=UTC) - timedelta(hours=7)


@pytest.fixture
def setup(db):
    with db() as s:
        if s.get(User, OWNER) is None:
            s.add(User(id=OWNER, timezone="Asia/Bangkok"))
        work = Calendar(user_id=OWNER, name="ที่ทำงาน", icloud_url="https://x/work/")
        home = Calendar(user_id=OWNER, name="บ้าน", is_default=True, icloud_url="https://x/home/")
        s.add_all([work, home])
        s.flush()
        rows = {
            "gym": Event(user_id=OWNER, kind="event", title="gym", all_day=False, calendar_id=home.id,
                         start_at=bkk(12, 11, 7), end_at=bkk(12, 11, 8), timezone="Asia/Bangkok"),
            "yoga": Event(user_id=OWNER, kind="event", title="yoga", all_day=False, calendar_id=home.id,
                          start_at=bkk(12, 7, 18), end_at=bkk(12, 7, 19), timezone="Asia/Bangkok", rrule="FREQ=WEEKLY"),
            "locked": Event(user_id=OWNER, kind="event", title="locked", all_day=False, calendar_id=home.id,
                            start_at=bkk(12, 12, 9), end_at=bkk(12, 12, 10), timezone="Asia/Bangkok",
                            edit_blocked="has changed occurrences made on the iPhone; edit it there for now"),
            "rent": Event(user_id=OWNER, kind="task", title="rent", due_date=date(2026, 12, 11), priority="high"),
            "trip": Event(user_id=OWNER, kind="event", title="trip", all_day=True, calendar_id=work.id,
                          start_date=date(2026, 12, 24), end_date=date(2026, 12, 27), timezone="Asia/Bangkok"),
        }
        s.add_all(rows.values())
        s.commit()
        return {"work": str(work.id), "home": str(home.id), **{k: str(v.id) for k, v in rows.items()}}


def run(db, name, **args):
    with db() as s:
        out = tools.run(s, OWNER, name, args, today=TODAY)
    json.dumps(out, ensure_ascii=False)
    return out


def proposal(db, name, **args):
    out = run(db, name, **args)
    assert "error" not in out, out
    return out["proposal"]


# ---------- create ----------

def test_create_timed(db, setup):
    p = proposal(db, "propose_create", title="Dentist", date="2026-12-11", start="14:00", end="15:00", calendar="ที่ทำงาน")
    assert p["action"] == "create" and p["event_id"] is None
    assert p["body"] == {"kind": "event", "title": "Dentist", "all_day": False, "start": "2026-12-11T07:00:00Z",
                         "end": "2026-12-11T08:00:00Z", "rrule": None, "due": None, "priority": None,
                         "calendar_id": setup["work"]}
    assert p["summary"] == "Add “Dentist”, Fri 11 Dec, 14:00–15:00, in ที่ทำงาน"


def test_create_defaults_to_one_hour_and_default_calendar(db, setup):
    p = proposal(db, "propose_create", title="Call", date="2026-12-11", start="23:30")
    assert (p["body"]["start"], p["body"]["end"]) == ("2026-12-11T16:30:00Z", "2026-12-11T17:30:00Z")
    assert p["body"]["calendar_id"] == setup["home"]
    assert p["summary"] == "Add “Call”, Fri 11 Dec, 23:30 – Sat 12 Dec, 00:30, in บ้าน"


def test_create_all_day_range_is_inclusive(db, setup):
    p = proposal(db, "propose_create", title="Holiday", date="2026-12-28", end_date="2026-12-30", all_day=True)
    assert (p["body"]["all_day"], p["body"]["start"], p["body"]["end"]) == (True, "2026-12-28", "2026-12-31")
    assert p["summary"] == "Add “Holiday”, Mon 28 Dec – Wed 30 Dec, in บ้าน"


def test_create_repeating(db, setup):
    p = proposal(db, "propose_create", title="Gym", date="2026-12-14", start="07:00", repeat="FREQ=WEEKLY;BYDAY=MO,WE")
    assert p["body"]["rrule"] == "FREQ=WEEKLY;BYDAY=MO,WE" and "repeats" in p["summary"]


def test_create_task(db, setup):
    p = proposal(db, "propose_create", kind="task", title="Pay rent", due="2026-12-18", priority="high")
    assert p["body"] == {"kind": "task", "title": "Pay rent", "all_day": False, "start": None, "end": None,
                         "rrule": None, "due": "2026-12-18", "priority": "high", "calendar_id": None}
    assert p["summary"] == "Add task “Pay rent”, due Fri 18 Dec, high priority"


@pytest.mark.parametrize("args,needle", [
    ({"title": "x", "start": "14:00"}, "date"),
    ({"title": "", "date": "2026-12-11", "start": "14:00"}, "title"),
    ({"title": "x", "date": "2026-12-11"}, "start"),  # timed needs a start time
    ({"title": "x", "date": "2026-12-11", "start": "2pm"}, "HH:MM"),
    ({"title": "x", "date": "2026-12-11", "start": "14:00", "end": "13:00"}, "after"),
    ({"title": "x", "date": "2026-12-11", "start": "14:00", "calendar": "Gym"}, "ที่ทำงาน"),  # lists real names
    ({"title": "x", "date": "2026-12-11", "start": "14:00", "repeat": "every day"}, "repeat"),
    ({"kind": "task", "title": "x", "priority": "urgent"}, "priority"),
])
def test_create_errors(db, setup, args, needle):
    assert needle in run(db, "propose_create", **args)["error"]


# ---------- update ----------

def test_move_keeps_duration(db, setup):
    p = proposal(db, "propose_update", event_id=setup["gym"], start="08:00")
    assert p["action"] == "update" and p["event_id"] == setup["gym"]
    assert p["body"] == {"all_day": False, "start": "2026-12-11T01:00:00Z", "end": "2026-12-11T02:00:00Z"}
    assert p["summary"] == "Move “gym” from Fri 11 Dec, 07:00–08:00 to Fri 11 Dec, 08:00–09:00"


def test_move_to_another_day(db, setup):
    p = proposal(db, "propose_update", event_id=setup["gym"], date="2026-12-14")
    assert (p["body"]["start"], p["body"]["end"]) == ("2026-12-14T00:00:00Z", "2026-12-14T01:00:00Z")


def test_rename(db, setup):
    p = proposal(db, "propose_update", event_id=setup["gym"], title="Gym with Ann")
    assert p["body"] == {"title": "Gym with Ann"} and p["summary"] == "Rename “gym” to “Gym with Ann”"


def test_rename_repeating_is_fine_but_retime_is_not(db, setup):
    assert proposal(db, "propose_update", event_id=setup["yoga"], title="Yin yoga")["body"] == {"title": "Yin yoga"}
    assert "repeating" in run(db, "propose_update", event_id=setup["yoga"], start="19:00")["error"]


def test_task_new_due(db, setup):
    p = proposal(db, "propose_update", event_id=setup["rent"], due="2026-12-15")
    assert p["body"] == {"due": "2026-12-15"} and p["summary"] == "Change “rent” due date to Tue 15 Dec"


@pytest.mark.parametrize("key,args,needle", [
    ("locked", {"title": "x"}, "iPhone"),
    (None, {"title": "x"}, "no event"),
    ("bad", {"title": "x"}, "no event"),
    ("gym", {}, "nothing to change"),
    ("gym", {"start": "07:00"}, "nothing to change"),  # same time
])
def test_update_errors(db, setup, key, args, needle):
    event_id = setup.get(key) if key in setup else (str(uuid.uuid4()) if key is None else "not-a-uuid")
    assert needle in run(db, "propose_update", event_id=event_id, **args)["error"]


def test_cannot_touch_another_users_event(db, setup):
    other = uuid.uuid4()
    with db() as s:
        s.add(User(id=other))
        e = Event(user_id=other, kind="event", title="theirs", all_day=True, start_date=date(2026, 12, 11),
                  end_date=date(2026, 12, 12))
        s.add(e)
        s.commit()
        eid = str(e.id)
    assert "no event" in run(db, "propose_update", event_id=eid, title="mine")["error"]
    assert "no event" in run(db, "propose_delete", event_id=eid)["error"]


# ---------- delete ----------

def test_delete(db, setup):
    p = proposal(db, "propose_delete", event_id=setup["gym"])
    assert {k: p[k] for k in ("action", "event_id", "body", "summary")} == {
        "action": "delete", "event_id": setup["gym"], "body": None, "summary": "Delete “gym”, Fri 11 Dec, 07:00–08:00"}


def test_delete_repeating_says_every_repeat(db, setup):
    assert proposal(db, "propose_delete", event_id=setup["yoga"])["summary"].startswith("Delete every repeat of “yoga”")


# ---------- proposals go through the real API unchanged ----------

def test_confirmed_proposals_are_accepted_by_the_api(db, setup, authed):
    create = proposal(db, "propose_create", title="Dentist", date="2026-12-11", start="14:00", calendar="ที่ทำงาน")
    r = authed.post("/api/events", json=create["body"])
    assert r.status_code == 201, r.text
    move = proposal(db, "propose_update", event_id=setup["gym"], date="2026-12-14", start="08:00")
    assert authed.patch(f"/api/events/{setup['gym']}", json=move["body"]).status_code == 200
    task = proposal(db, "propose_create", kind="task", title="Pay rent", due="2026-12-18")
    assert authed.post("/api/events", json=task["body"]).status_code == 201
    allday = proposal(db, "propose_create", title="Holiday", date="2026-12-28", end_date="2026-12-30", all_day=True)
    assert authed.post("/api/events", json=allday["body"]).status_code == 201


# ---------- in the chat loop ----------

def test_chat_returns_proposals_and_writes_nothing(db, setup):
    model = FakeModel(call("propose_create", title="Dentist", date="2026-12-11", start="14:00"),
                      text("I've prepared it; tap Confirm to add it."))
    with db() as s:
        before = s.scalars(select(Event.id)).all()
        out = agent.chat(s, OWNER, [{"role": "user", "text": "add dentist fri 2pm"}], model, now=NOW)
    with db() as s:
        assert s.scalars(select(Event.id)).all() == before
    assert len(out["proposals"]) == 1 and out["proposals"][0]["summary"].startswith("Add “Dentist”")
    assert out["proposals"][0]["id"] == 1
    seen = model.requests[1]["contents"][-1]["parts"][0]["functionResponse"]["response"]
    assert seen["proposal"] == 1 and "confirm" in seen["status"] and "body" not in json.dumps(seen)


def test_too_many_proposals(db, setup):
    calls = {"role": "model", "parts": [
        {"functionCall": {"name": "propose_delete", "args": {"event_id": setup["gym"]}}}] * (agent.MAX_PROPOSALS + 2)}
    with db() as s:
        out = agent.chat(s, OWNER, [{"role": "user", "text": "q"}], FakeModel(calls, text("ok")), now=NOW)
    assert len(out["proposals"]) == agent.MAX_PROPOSALS


def test_prompt_explains_confirm(db, setup):
    model = FakeModel(text("ok"))
    with db() as s:
        agent.chat(s, OWNER, [{"role": "user", "text": "q"}], model, now=NOW)
    system = model.requests[0]["system"]
    assert "propose_" in system and "Confirm" in system and "cannot add" not in system


def test_out_of_time_with_cards_says_they_are_ready(db, setup):
    ticks = iter([0, 0, 9, 9, 9])
    model = FakeModel(call("propose_delete", event_id=setup["gym"]), text("never reached"))
    with db() as s:
        out = agent.chat(s, OWNER, [{"role": "user", "text": "q"}], model, now=NOW, clock=lambda: next(ticks))
    assert len(out["proposals"]) == 1 and out["reply"] == agent.CARDS_READY
