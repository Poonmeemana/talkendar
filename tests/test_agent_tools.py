"""Calendar tools for the assistant: plain code, no AI. Dates are local (Asia/Bangkok), ranges inclusive."""
import json
import uuid
from datetime import date, datetime, timedelta, timezone

import pytest

from api.models import Calendar, Event, User
from api.services import agent_tools as tools
from tests.conftest import OWNER

UTC = timezone.utc
TODAY = date(2026, 12, 9)  # Wednesday
SECRET_NOTE = "door code 4471"


@pytest.fixture
def cal(db):
    """Owner with two calendars; returns helpers to add rows."""
    with db() as s:
        s.add(User(id=OWNER, timezone="Asia/Bangkok"))
        work = Calendar(user_id=OWNER, name="ที่ทำงาน", color="#CC73E1")
        home = Calendar(user_id=OWNER, name="บ้าน", color="#34AADC", is_default=True)
        s.add_all([work, home])
        s.commit()
        ids = {"work": work.id, "home": home.id}

    def add(title, start=None, end=None, *, day=None, end_day=None, cal="work", rrule=None, user=OWNER, **kw):
        row = Event(user_id=user, kind=kw.pop("kind", "event"), title=title, notes=SECRET_NOTE,
                    calendar_id=ids[cal] if cal else None, rrule=rrule, timezone="Asia/Bangkok", **kw)
        if day:
            row.all_day, row.start_date, row.end_date = True, day, end_day or date.fromordinal(day.toordinal() + 1)
        elif start:
            row.all_day, row.start_at, row.end_at = False, start, end
        with db() as s:
            s.add(row)
            s.commit()
            return str(row.id)

    return add


def bkk(y, m, d, h, mi=0):
    """Bangkok wall time -> UTC datetime."""
    return datetime(y, m, d, h, mi, tzinfo=UTC) - timedelta(hours=7)


def run(db, name, **args):
    with db() as s:
        out = tools.run(s, OWNER, name, args, today=TODAY)
    json.dumps(out, ensure_ascii=False)  # must be JSON-ready
    return out


# ---------- shape and privacy ----------

def test_item_shape_is_local_and_small(db, cal):
    eid = cal("standup", bkk(2026, 12, 10, 9), bkk(2026, 12, 10, 9, 30))
    out = run(db, "list_events", **{"from": "2026-12-10", "to": "2026-12-10"})
    assert out["items"] == [{
        "id": eid, "kind": "event", "title": "standup", "date": "2026-12-10", "start": "09:00",
        "end": "09:30", "end_date": "2026-12-10", "all_day": False, "calendar": "ที่ทำงาน", "recurring": False,
    }]
    assert out["truncated"] is False


def test_all_day_and_task_shapes(db, cal):
    cal("trip", day=date(2026, 12, 24), end_day=date(2026, 12, 27), cal="home")
    cal("rent", kind="task", cal=None, due_date=date(2026, 12, 11), priority="high")
    items = run(db, "list_events", **{"from": "2026-12-01", "to": "2026-12-31"})["items"]
    trip, rent = (next(i for i in items if i["title"] == t) for t in ("trip", "rent"))
    assert (trip["date"], trip["end_date"], trip["all_day"], trip["start"]) == ("2026-12-24", "2026-12-26", True, None)
    assert (rent["kind"], rent["due"], rent["priority"], rent["calendar"]) == ("task", "2026-12-11", "high", None)


@pytest.mark.parametrize("name,args", [
    ("list_events", {"from": "2026-12-01", "to": "2026-12-31"}),
    ("search_events", {"text": "dentist"}),
    ("free_days", {"from": "2026-12-01", "to": "2026-12-31"}),
    ("free_slots", {"from": "2026-12-10", "to": "2026-12-10", "minutes": 30}),
    ("summarize", {"from": "2026-12-01", "to": "2026-12-31"}),
])
def test_notes_never_leave_the_server(db, cal, name, args):
    cal("dentist", bkk(2026, 12, 10, 9), bkk(2026, 12, 10, 10))
    cal("dentist trip", day=date(2026, 12, 12))
    text = json.dumps(run(db, name, **args), ensure_ascii=False)
    assert SECRET_NOTE not in text and "notes" not in text and "icloud" not in text


def test_other_users_events_are_invisible(db, cal):
    other = uuid.uuid4()
    with db() as s:
        s.add(User(id=other))
        s.commit()
    cal("theirs", bkk(2026, 12, 10, 9), bkk(2026, 12, 10, 10), user=other, cal=None)
    assert run(db, "list_events", **{"from": "2026-12-10", "to": "2026-12-10"})["items"] == []
    assert run(db, "search_events", text="theirs")["upcoming"] == []


# ---------- list_events ----------

def test_list_expands_repeats_and_sorts(db, cal):
    cal("gym", bkk(2026, 12, 7, 7), bkk(2026, 12, 7, 8), rrule="FREQ=WEEKLY;BYDAY=MO,WE")
    cal("trip", day=date(2026, 12, 9))
    items = run(db, "list_events", **{"from": "2026-12-07", "to": "2026-12-13"})["items"]
    assert [(i["date"], i["title"]) for i in items] == [
        ("2026-12-07", "gym"), ("2026-12-09", "trip"), ("2026-12-09", "gym")]
    assert all(i["recurring"] for i in items if i["title"] == "gym")


def test_list_range_is_inclusive_in_bangkok_time(db, cal):
    cal("late", bkk(2026, 12, 31, 23), bkk(2026, 12, 31, 23, 30))  # 16:00 UTC on the 31st
    cal("new year", bkk(2027, 1, 1, 0, 30), bkk(2027, 1, 1, 1))  # 17:30 UTC on the 31st
    titles = [i["title"] for i in run(db, "list_events", **{"from": "2026-12-31", "to": "2026-12-31"})["items"]]
    assert titles == ["late"]


def test_list_is_capped(db, cal):
    cal("daily", bkk(2026, 1, 1, 9), bkk(2026, 1, 1, 10), rrule="FREQ=DAILY")
    out = run(db, "list_events", **{"from": "2026-01-01", "to": "2026-12-31"})
    assert len(out["items"]) == tools.MAX_ITEMS and out["truncated"] is True and out["total"] == 365


@pytest.mark.parametrize("args,needle", [
    ({"from": "2026-12-31", "to": "2026-12-01"}, "before"),
    ({"from": "31/12/2026", "to": "2027-01-01"}, "YYYY-MM-DD"),
    ({"from": "2026-01-01", "to": "2027-12-31"}, "days"),
    ({"from": "2026-12-01"}, "to"),
])
def test_bad_ranges_return_an_error_not_an_exception(db, cal, args, needle):
    out = run(db, "list_events", **args)
    assert needle in out["error"]


def test_unknown_tool(db, cal):
    assert "unknown tool" in run(db, "drop_tables")["error"]


# ---------- search_events ----------

def test_search_splits_upcoming_and_past(db, cal):
    cal("Dentist check", bkk(2026, 6, 1, 9), bkk(2026, 6, 1, 10))
    cal("dentist", bkk(2026, 12, 20, 9), bkk(2026, 12, 20, 10))
    cal("dentist again", bkk(2027, 3, 1, 9), bkk(2027, 3, 1, 10))
    cal("lunch", bkk(2026, 12, 21, 12), bkk(2026, 12, 21, 13))
    out = run(db, "search_events", text="DENTIST")
    assert [i["date"] for i in out["upcoming"]] == ["2026-12-20", "2027-03-01"]  # soonest first
    assert [i["date"] for i in out["past"]] == ["2026-06-01"]  # most recent first


def test_search_repeating_event_gives_next_few(db, cal):
    cal("yoga", bkk(2026, 1, 5, 18), bkk(2026, 1, 5, 19), rrule="FREQ=WEEKLY")
    out = run(db, "search_events", text="yoga")
    assert len(out["upcoming"]) == tools.MAX_SEARCH and out["upcoming"][0]["date"] == "2026-12-14"


def test_search_needs_text(db, cal):
    assert "error" in run(db, "search_events", text="  ")


# ---------- free_days ----------

def test_free_days(db, cal):
    cal("meeting", bkk(2026, 12, 10, 9), bkk(2026, 12, 10, 10))
    cal("birthday", day=date(2026, 12, 11))
    cal("overnight", bkk(2026, 12, 12, 23), bkk(2026, 12, 13, 1))  # touches the 12th and 13th
    cal("rent", kind="task", cal=None, due_date=date(2026, 12, 14))  # tasks don't make a day busy
    out = run(db, "free_days", **{"from": "2026-12-09", "to": "2026-12-15"})
    assert out["free"] == ["2026-12-09", "2026-12-14", "2026-12-15"]
    assert out["only_all_day"] == [{"date": "2026-12-11", "titles": ["birthday"]}]


# ---------- free_slots ----------

def test_free_slots_skip_busy_times(db, cal):
    cal("standup", bkk(2026, 12, 10, 9), bkk(2026, 12, 10, 10))
    cal("lunch", bkk(2026, 12, 10, 12), bkk(2026, 12, 10, 13, 30))
    cal("holiday", day=date(2026, 12, 10))  # all-day events don't block time
    out = run(db, "free_slots", **{"from": "2026-12-10", "to": "2026-12-10", "minutes": 60,
                                   "day_start": "08:00", "day_end": "18:00"})
    assert out["slots"] == [
        {"date": "2026-12-10", "start": "08:00", "end": "09:00"},
        {"date": "2026-12-10", "start": "10:00", "end": "12:00"},
        {"date": "2026-12-10", "start": "13:30", "end": "18:00"},
    ]


def test_free_slots_overlaps_and_short_gaps(db, cal):
    cal("a", bkk(2026, 12, 10, 8), bkk(2026, 12, 10, 10))
    cal("b", bkk(2026, 12, 10, 9), bkk(2026, 12, 10, 11))  # overlaps a
    cal("c", bkk(2026, 12, 10, 11, 20), bkk(2026, 12, 10, 20))  # leaves a 20-minute gap
    out = run(db, "free_slots", **{"from": "2026-12-10", "to": "2026-12-11", "minutes": 30})
    assert out["slots"] == [{"date": "2026-12-11", "start": "08:00", "end": "20:00"}]


def test_free_slots_validates(db, cal):
    assert "error" in run(db, "free_slots", **{"from": "2026-12-10", "to": "2026-12-10", "minutes": 0})
    assert "error" in run(db, "free_slots", **{"from": "2026-12-10", "to": "2026-12-10", "minutes": 30,
                                               "day_start": "18:00", "day_end": "09:00"})
    assert "error" in run(db, "free_slots", **{"from": "2026-12-01", "to": "2027-03-01", "minutes": 30})


# ---------- summarize ----------

def test_summarize(db, cal):
    cal("standup", bkk(2026, 12, 7, 9), bkk(2026, 12, 7, 9, 30), rrule="FREQ=WEEKLY;BYDAY=MO,TU")  # 8 in Dec
    cal("party", bkk(2026, 12, 8, 19), bkk(2026, 12, 8, 22), cal="home")
    cal("trip", day=date(2026, 12, 24), end_day=date(2026, 12, 27), cal="home")
    cal("rent", kind="task", cal=None, due_date=date(2026, 12, 11))
    out = run(db, "summarize", **{"from": "2026-12-01", "to": "2026-12-31"})
    assert out["events"] == 10 and out["tasks"] == 1
    assert out["by_calendar"] == {"ที่ทำงาน": 8, "บ้าน": 2}
    assert out["by_weekday"]["Mon"] == 4 and out["by_weekday"]["Tue"] == 5 and out["by_weekday"]["Thu"] == 1
    assert out["busiest_days"][0] == {"date": "2026-12-08", "count": 2}
    assert out["all_day"] == [{"title": "trip", "date": "2026-12-24", "end_date": "2026-12-26"}]
    assert out["busy_days"] == 11 and out["days"] == 31
    assert out["top_titles"][0] == {"title": "standup", "count": 8}
    assert len(out["items"]) == 11  # small enough to list everything


def test_summarize_big_range_leaves_out_items(db, cal):
    cal("daily", bkk(2026, 1, 1, 9), bkk(2026, 1, 1, 10), rrule="FREQ=DAILY")
    out = run(db, "summarize", **{"from": "2026-01-01", "to": "2026-12-31"})
    assert out["events"] == 365 and "items" not in out and out["busy_days"] == 365


def test_summarize_small_range_includes_items(db, cal):
    cal("party", bkk(2026, 12, 8, 19), bkk(2026, 12, 8, 22))
    out = run(db, "summarize", **{"from": "2026-12-08", "to": "2026-12-08"})
    assert [i["title"] for i in out["items"]] == ["party"]


# ---------- declarations ----------

def test_every_tool_has_a_declaration():
    names = {d["name"] for d in tools.DECLARATIONS}
    assert names == set(tools.TOOLS)
    for d in tools.DECLARATIONS:
        assert d["description"] and d["parameters"]["type"] == "object"
