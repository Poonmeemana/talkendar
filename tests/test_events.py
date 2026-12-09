import uuid
from datetime import date, datetime, timezone

import pytest
from sqlalchemy import select

from api.models import Event, User

DEC = {"from": "2026-12-01", "to": "2027-01-01"}  # local dates (Asia/Bangkok), `to` exclusive


def timed(title="meeting", start="2026-12-23T07:00:00Z", end="2026-12-23T08:00:00Z", **kw):
    return {"kind": "event", "title": title, "all_day": False, "start": start, "end": end, **kw}


def all_day(title="trip", start="2026-12-23", end="2026-12-24", **kw):
    return {"kind": "event", "title": title, "all_day": True, "start": start, "end": end, **kw}


def create(client, body):
    r = client.post("/api/events", json=body)
    assert r.status_code == 201, r.text
    return r.json()


def listed(client, rng=DEC):
    r = client.get("/api/events", params=rng)
    assert r.status_code == 200, r.text
    return r.json()["items"]


# ---------- create ----------

def test_create_timed_event(authed):
    e = create(authed, timed())
    assert e["title"] == "meeting" and e["all_day"] is False
    assert (e["start"], e["end"]) == ("2026-12-23T07:00:00Z", "2026-12-23T08:00:00Z")
    assert e["timezone"] == "Asia/Bangkok" and e["rrule"] is None
    uuid.UUID(e["id"])


def test_create_timed_event_accepts_offsets(authed):
    e = create(authed, timed(start="2026-12-23T14:00:00+07:00", end="2026-12-23T15:00:00+07:00"))
    assert (e["start"], e["end"]) == ("2026-12-23T07:00:00Z", "2026-12-23T08:00:00Z")


def test_create_all_day_event(authed, db):
    e = create(authed, all_day())
    assert (e["start"], e["end"], e["all_day"]) == ("2026-12-23", "2026-12-24", True)
    with db() as s:
        row = s.scalars(select(Event)).one()
        assert (row.start_date, row.end_date, row.start_at) == (date(2026, 12, 23), date(2026, 12, 24), None)


def test_create_task(authed):
    t = create(authed, {"kind": "task", "title": "pay rent", "due": "2026-12-11", "priority": "high"})
    assert (t["kind"], t["due"], t["priority"], t["start"]) == ("task", "2026-12-11", "high", None)
    t2 = create(authed, {"kind": "task", "title": "send report", "due": "2026-12-11T10:00:00Z"})
    assert t2["due"] == "2026-12-11T10:00:00Z"


def test_notes_are_stored(authed):
    assert create(authed, timed(notes="room 4"))["notes"] == "room 4"


@pytest.mark.parametrize("body", [
    timed(start="2026-12-23T07:00:00"),  # no timezone
    timed(start="2026-12-23T08:00:00Z", end="2026-12-23T07:00:00Z"),  # ends before it starts
    timed(end="2026-12-23T07:00:00Z"),  # zero length
    timed(start="2026-12-23", end="2026-12-24"),  # dates on a timed event
    all_day(start="2026-12-23T07:00:00Z", end="2026-12-24T07:00:00Z"),  # times on an all-day event
    all_day(start="2026-12-23", end="2026-12-23"),  # empty all-day range
    timed(title=""),
    timed(title="   "),
    timed(rrule="FREQ=SOMETIMES"),
    timed(rrule="FREQ=WEEKLY\nX-INJECT:1"),
    {"kind": "task", "title": "x", "start": "2026-12-23T07:00:00Z"},  # tasks have no start
    {"kind": "task", "title": "x", "rrule": "FREQ=DAILY"},
    {"kind": "task", "title": "x", "priority": "urgent"},
    {"kind": "note", "title": "x"},
    {"kind": "event", "title": "x", "all_day": False},  # missing times
])
def test_invalid_input_rejected(authed, body):
    assert authed.post("/api/events", json=body).status_code == 422


def test_requires_login(client):
    assert client.post("/api/events", json=timed()).status_code == 401
    assert client.get("/api/events", params=DEC).status_code == 401


# ---------- list by range ----------

def test_list_returns_events_in_range_only(authed):
    create(authed, timed("in"))
    create(authed, timed("before", start="2026-11-20T07:00:00Z", end="2026-11-20T08:00:00Z"))
    create(authed, timed("after", start="2027-01-05T07:00:00Z", end="2027-01-05T08:00:00Z"))
    assert [e["title"] for e in listed(authed)] == ["in"]


def test_range_uses_local_dates(authed):
    # 30 Nov 18:00 UTC = 1 Dec 01:00 Bangkok -> in December
    create(authed, timed("early", start="2026-11-30T18:00:00Z", end="2026-11-30T19:00:00Z"))
    # 31 Dec 17:30 UTC = 1 Jan 00:30 Bangkok -> not in December
    create(authed, timed("late", start="2026-12-31T17:30:00Z", end="2026-12-31T18:00:00Z"))
    assert [e["title"] for e in listed(authed)] == ["early"]


def test_event_overlapping_range_edge_is_included(authed):
    # 30 Nov 23:00 -> 1 Dec 01:00 Bangkok
    create(authed, timed("overnight", start="2026-11-30T16:00:00Z", end="2026-11-30T18:00:00Z"))
    assert [e["title"] for e in listed(authed)] == ["overnight"]


def test_all_day_end_is_exclusive(authed):
    create(authed, all_day("nov 30", start="2026-11-30", end="2026-12-01"))
    create(authed, all_day("dec 31", start="2026-12-31", end="2027-01-01"))
    assert [e["title"] for e in listed(authed)] == ["dec 31"]


def test_items_sorted_by_start_all_day_first(authed):
    create(authed, timed("b", start="2026-12-23T07:00:00Z", end="2026-12-23T08:00:00Z"))
    create(authed, all_day("a", start="2026-12-23", end="2026-12-24"))
    create(authed, timed("c", start="2026-12-24T01:00:00Z", end="2026-12-24T02:00:00Z"))
    assert [e["title"] for e in listed(authed)] == ["a", "b", "c"]


def test_tasks_listed_by_due_date(authed):
    create(authed, {"kind": "task", "title": "due in dec", "due": "2026-12-11"})
    create(authed, {"kind": "task", "title": "due in jan", "due": "2027-01-11"})
    create(authed, {"kind": "task", "title": "no due"})
    assert [e["title"] for e in listed(authed)] == ["due in dec"]


@pytest.mark.parametrize("rng", [
    {"from": "2027-01-01", "to": "2026-12-01"},
    {"from": "2026-12-01", "to": "2026-12-01"},
    {"from": "2026-01-01", "to": "2027-03-01"},  # more than 400 days
    {"from": "nope", "to": "2027-01-01"},
])
def test_bad_ranges_rejected(authed, rng):
    assert authed.get("/api/events", params=rng).status_code == 422


# ---------- recurring ----------

def test_weekly_recurring_expanded_in_range(authed):
    # Mon+Wed 19:00 Bangkok from Wed 9 Dec
    e = create(authed, timed("yoga", start="2026-12-09T12:00:00Z", end="2026-12-09T13:00:00Z",
                             rrule="FREQ=WEEKLY;BYDAY=MO,WE"))
    items = listed(authed)
    assert [i["start"] for i in items] == [f"2026-12-{d:02d}T12:00:00Z" for d in (9, 14, 16, 21, 23, 28, 30)]
    assert all(i["id"] == e["id"] and i["recurring"] and i["end"][11:] == "13:00:00Z" for i in items)


def test_recurring_started_before_range_appears(authed):
    create(authed, timed("standup", start="2026-11-02T02:00:00Z", end="2026-11-02T02:15:00Z", rrule="FREQ=DAILY"))
    items = listed(authed, {"from": "2026-12-10", "to": "2026-12-13"})
    assert [i["start"] for i in items] == ["2026-12-10T02:00:00Z", "2026-12-11T02:00:00Z", "2026-12-12T02:00:00Z"]


def test_recurring_until_and_count_stop(authed):
    create(authed, timed("a", start="2026-12-01T02:00:00Z", end="2026-12-01T03:00:00Z", rrule="FREQ=DAILY;COUNT=3"))
    create(authed, timed("b", start="2026-12-01T05:00:00Z", end="2026-12-01T06:00:00Z",
                         rrule="FREQ=DAILY;UNTIL=20261202T235959Z"))
    assert [(i["title"], i["start"][:10]) for i in listed(authed)] == [
        ("a", "2026-12-01"), ("b", "2026-12-01"), ("a", "2026-12-02"), ("b", "2026-12-02"), ("a", "2026-12-03")]


def test_all_day_recurring(authed):
    create(authed, all_day("bin day", start="2026-12-07", end="2026-12-08", rrule="FREQ=WEEKLY"))
    items = listed(authed)
    assert [(i["start"], i["end"]) for i in items] == [
        ("2026-12-07", "2026-12-08"), ("2026-12-14", "2026-12-15"), ("2026-12-21", "2026-12-22"),
        ("2026-12-28", "2026-12-29")]


def test_yearly_birthday_far_from_start(authed):
    create(authed, all_day("mom", start="2020-12-25", end="2020-12-26", rrule="FREQ=YEARLY"))
    assert [i["start"] for i in listed(authed)] == ["2026-12-25"]


# ---------- update / delete ----------

def test_patch_title_and_times(authed):
    e = create(authed, timed())
    r = authed.patch(f"/api/events/{e['id']}", json={"title": "moved", "start": "2026-12-24T07:00:00Z",
                                                     "end": "2026-12-24T09:00:00Z"})
    assert r.status_code == 200, r.text
    assert (r.json()["title"], r.json()["start"], r.json()["end"]) == ("moved", "2026-12-24T07:00:00Z", "2026-12-24T09:00:00Z")


def test_patch_to_all_day(authed, db):
    e = create(authed, timed())
    r = authed.patch(f"/api/events/{e['id']}", json={"all_day": True, "start": "2026-12-23", "end": "2026-12-24"})
    assert r.status_code == 200, r.text
    with db() as s:
        row = s.get(Event, uuid.UUID(e["id"]))
        assert (row.all_day, row.start_at, row.start_date) == (True, None, date(2026, 12, 23))


def test_patch_invalid_rejected_and_unchanged(authed):
    e = create(authed, timed())
    assert authed.patch(f"/api/events/{e['id']}", json={"end": "2026-12-23T06:00:00Z"}).status_code == 422
    assert listed(authed)[0]["end"] == "2026-12-23T08:00:00Z"


def test_patch_can_clear_rrule(authed):
    e = create(authed, timed(rrule="FREQ=DAILY"))
    r = authed.patch(f"/api/events/{e['id']}", json={"rrule": None})
    assert r.json()["rrule"] is None and len(listed(authed)) == 1


def test_delete_is_soft_and_hides_event(authed, db):
    e = create(authed, timed())
    assert authed.delete(f"/api/events/{e['id']}").status_code == 204
    assert listed(authed) == []
    assert authed.delete(f"/api/events/{e['id']}").status_code == 404
    with db() as s:
        assert s.get(Event, uuid.UUID(e["id"])).deleted_at is not None  # kept until the delete is pushed


def test_unknown_id_404(authed):
    assert authed.patch(f"/api/events/{uuid.uuid4()}", json={"title": "x"}).status_code == 404
    assert authed.delete("/api/events/not-a-uuid").status_code == 404


# ---------- user isolation ----------

def test_other_users_events_are_invisible(authed, db):
    with db() as s:
        other = User(id=uuid.uuid4())
        s.add(other)
        s.flush()
        row = Event(user_id=other.id, kind="event", title="secret", all_day=False,
                    start_at=datetime(2026, 12, 23, 7, tzinfo=timezone.utc),
                    end_at=datetime(2026, 12, 23, 8, tzinfo=timezone.utc))
        s.add(row)
        s.commit()
        other_id = row.id
    assert listed(authed) == []
    assert authed.patch(f"/api/events/{other_id}", json={"title": "mine now"}).status_code == 404
    assert authed.delete(f"/api/events/{other_id}").status_code == 404
