"""Daily question cap, event chips under answers, and Undo data on cards."""
import json
from datetime import date, datetime, timedelta, timezone

import pytest
from sqlalchemy import select

from api.index import app
from api.models import Calendar, Event, User
from api.services import agent, gemini
from tests.conftest import OWNER
from tests.test_agent import NOW, FakeModel, call, text

UTC = timezone.utc
NOTE = "door code 4471"


def bkk(d, h, mi=0):
    return datetime(2026, 12, d, h, mi, tzinfo=UTC) - timedelta(hours=7)


@pytest.fixture
def ids(db):
    with db() as s:
        if s.get(User, OWNER) is None:
            s.add(User(id=OWNER, timezone="Asia/Bangkok"))
        cal = Calendar(user_id=OWNER, name="บ้าน", is_default=True)
        s.add(cal)
        s.flush()
        rows = {
            "standup": Event(user_id=OWNER, kind="event", title="Standup", all_day=False, calendar_id=cal.id,
                             start_at=bkk(10, 9), end_at=bkk(10, 9, 30), timezone="Asia/Bangkok", notes=NOTE),
            "dentist": Event(user_id=OWNER, kind="event", title="Dentist", all_day=False, calendar_id=cal.id,
                             start_at=bkk(11, 14), end_at=bkk(11, 15), timezone="Asia/Bangkok", notes=NOTE),
            "trip": Event(user_id=OWNER, kind="event", title="Trip", all_day=True, calendar_id=cal.id,
                          start_date=date(2026, 12, 12), end_date=date(2026, 12, 14), timezone="Asia/Bangkok"),
        }
        s.add_all(rows.values())
        s.commit()
        return {k: str(v.id) for k, v in rows.items()} | {"cal": str(cal.id)}


def chat(db, model, q="q"):
    with db() as s:
        return agent.chat(s, OWNER, [{"role": "user", "text": q}], model, now=NOW)


# ---------- chips ----------

def test_chips_are_the_events_the_answer_mentions(db, ids):
    model = FakeModel(call("list_events", **{"from": "2026-12-10", "to": "2026-12-12"}),
                      text("Tomorrow you have Standup at 09:00."))
    out = chat(db, model)
    assert out["events"] == [{"id": ids["standup"], "kind": "event", "title": "Standup", "date": "2026-12-10",
                              "start": "09:00", "all_day": False}]


def test_chips_match_case_insensitively_and_dedupe(db, ids):
    model = FakeModel(call("list_events", **{"from": "2026-12-10", "to": "2026-12-12"}),
                      call("search_events", text="dentist"),
                      text("- standup Thu\n- DENTIST Fri\n- Trip Sat–Sun"))
    out = chat(db, model)
    assert [(c["title"], c["date"]) for c in out["events"]] == [
        ("Standup", "2026-12-10"), ("Dentist", "2026-12-11"), ("Trip", "2026-12-12")]


def test_chips_include_events_in_cards(db, ids):
    model = FakeModel(call("propose_delete", event_id=ids["dentist"]), text("Ready to confirm."))
    assert [c["title"] for c in chat(db, model)["events"]] == ["Dentist"]


def test_chips_are_capped(db, ids):
    with db() as s:
        cal_id = s.scalar(select(Calendar.id))
        for i in range(12):
            s.add(Event(user_id=OWNER, kind="event", title=f"Thing {i}", all_day=True, calendar_id=cal_id,
                        start_date=date(2026, 12, 20), end_date=date(2026, 12, 21), timezone="Asia/Bangkok"))
        s.commit()
    model = FakeModel(call("list_events", **{"from": "2026-12-20", "to": "2026-12-20"}),
                      text(", ".join(f"Thing {i}" for i in range(12))))
    assert len(chat(db, model)["events"]) == agent.MAX_CHIPS


def test_no_tools_no_chips(db, ids):
    assert chat(db, FakeModel(text("Hi! Standup is a nice word.")))["events"] == []


# ---------- undo data on cards ----------

def test_update_card_carries_the_old_values(db, ids, authed):
    model = FakeModel(call("propose_update", event_id=ids["dentist"], start="16:00"), text("ok"))
    card = chat(db, model)["proposals"][0]
    assert card["undo"] == {"all_day": False, "start": "2026-12-11T07:00:00Z", "end": "2026-12-11T08:00:00Z"}
    assert authed.patch(f"/api/events/{ids['dentist']}", json=card["body"]).status_code == 200
    assert authed.patch(f"/api/events/{ids['dentist']}", json=card["undo"]).status_code == 200


def test_delete_card_carries_a_recreate_body(db, ids, authed):
    model = FakeModel(call("propose_delete", event_id=ids["dentist"]), text("ok"))
    card = chat(db, model)["proposals"][0]
    undo = card["undo"]
    assert undo["title"] == "Dentist" and undo["notes"] == NOTE and undo["calendar_id"] == ids["cal"]
    assert authed.delete(f"/api/events/{ids['dentist']}").status_code == 204
    assert authed.post("/api/events", json=undo).status_code == 201


def test_undo_data_never_reaches_the_model(db, ids):
    model = FakeModel(call("propose_delete", event_id=ids["dentist"]), text("ok"))
    chat(db, model)
    assert NOTE not in json.dumps(model.requests, ensure_ascii=False)


def test_create_card_has_no_undo_body(db, ids):
    model = FakeModel(call("propose_create", title="Gym", date="2026-12-15", start="07:00"), text("ok"))
    assert chat(db, model)["proposals"][0]["undo"] is None


def test_up_to_ten_cards(db, ids):
    assert agent.MAX_PROPOSALS == 10


# ---------- daily cap (20 questions a day, owner's local day) ----------

def post(authed, q="hi"):
    return authed.post("/api/chat", json={"messages": [{"role": "user", "text": q}]})


@pytest.fixture
def fake_model():
    yield lambda *replies: setattr(app.state, "model", FakeModel(*replies))
    app.state.model = None


def test_quota_starts_full(authed):
    assert authed.get("/api/chat/quota").json() == {"limit": 20, "remaining": 20}


def test_each_answer_uses_one(authed, fake_model):
    fake_model(text("a"), text("b"))
    assert post(authed).json()["remaining"] == 19
    assert post(authed).json()["remaining"] == 18
    assert authed.get("/api/chat/quota").json()["remaining"] == 18


def test_failed_answers_are_free(authed, fake_model):
    fake_model(gemini.GeminiError("busy"), gemini.GeminiError("busy"))
    assert post(authed).status_code == 503
    assert authed.get("/api/chat/quota").json()["remaining"] == 20


def test_limit_reached(authed, db, fake_model):
    with db() as s:
        user = s.get(User, OWNER)
        user.ask_day, user.ask_count = agent.local_day(datetime.now(UTC), "Asia/Bangkok"), 20
        s.commit()
    fake_model(text("never"))
    r = post(authed)
    assert r.status_code == 429 and "20 questions" in r.json()["detail"]
    assert app.state.model.requests == []  # the model was not called


def test_new_day_resets(authed, db, fake_model):
    with db() as s:
        user = s.get(User, OWNER)
        user.ask_day = agent.local_day(datetime.now(UTC), "Asia/Bangkok") - timedelta(days=1)
        user.ask_count = 20
        s.commit()
    fake_model(text("hi"))
    assert post(authed).json()["remaining"] == 19


def test_local_day_is_bangkok():
    assert agent.local_day(datetime(2026, 12, 9, 18, tzinfo=UTC), "Asia/Bangkok") == date(2026, 12, 10)
