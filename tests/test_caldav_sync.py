import uuid
from datetime import date, datetime, timezone

import pytest
from icalendar import Calendar as ICal
from sqlalchemy import select

from api.index import app
from api.models import Calendar, Event
from api.services import caldav_sync as sync
from tests.conftest import OWNER

UTC = timezone.utc
CAL_URL = "https://p51-caldav.icloud.com/123/calendars/home/"


class FakeCloud:
    """Stands in for iCloud: records calls, returns scripted statuses."""

    def __init__(self, put_status=201, delete_status=204, fail=False):
        self.puts, self.deletes = [], []
        self.put_status, self.delete_status, self.fail = put_status, delete_status, fail
        self.calendars = [("ที่ทำงาน", CAL_URL.replace("home", "work")), ("ปฏิทิน", CAL_URL)]
        self.errors = []
        self.n = 0

    def put(self, url, ics, etag):
        if self.fail:
            raise ConnectionError("iCloud unreachable")
        self.n += 1
        self.puts.append({"url": url, "ics": ics, "etag": etag})
        return self.put_status, (f'"etag-{self.n}"' if self.put_status < 300 else None)

    def delete(self, url, etag):
        if self.fail:
            raise ConnectionError("iCloud unreachable")
        self.deletes.append({"url": url, "etag": etag})
        return self.delete_status

    def discover(self):
        return list(self.calendars), list(self.errors)


def timed_row(**kw):
    defaults = dict(id=uuid.uuid4(), user_id=OWNER, kind="event", title="ประชุม meeting", all_day=False,
                    start_at=datetime(2026, 12, 23, 7, tzinfo=UTC), end_at=datetime(2026, 12, 23, 8, tzinfo=UTC),
                    timezone="Asia/Bangkok")
    return Event(**{**defaults, **kw})


def vevent(ics):
    return next(c for c in ICal.from_ical(ics).walk() if c.name == "VEVENT")


# ---------- event -> iCalendar ----------

def test_ics_timed_event_uses_local_timezone():
    row = timed_row()
    ics = sync.to_ics(row, "uid-1")
    ev = vevent(ics)
    assert str(ev["uid"]) == "uid-1"
    assert str(ev["summary"]) == "ประชุม meeting"
    assert ev["dtstart"].dt == row.start_at and ev["dtend"].dt == row.end_at  # same instants
    assert ev["dtstart"].params["TZID"] == "Asia/Bangkok"
    assert ev["dtstart"].dt.hour == 14  # 14:00 local on the iPhone
    assert "BEGIN:VTIMEZONE" in ics and "TZID:Asia/Bangkok" in ics


def test_ics_all_day_event_uses_dates():
    row = timed_row(all_day=True, start_at=None, end_at=None, start_date=date(2026, 12, 23), end_date=date(2026, 12, 24))
    ev = vevent(sync.to_ics(row, "uid-2"))
    assert ev["dtstart"].dt == date(2026, 12, 23) and ev["dtend"].dt == date(2026, 12, 24)
    assert not isinstance(ev["dtstart"].dt, datetime)


def test_ics_recurring_and_notes():
    row = timed_row(rrule="FREQ=WEEKLY;BYDAY=MO,WE", notes="room 4\nbring laptop")
    ev = vevent(sync.to_ics(row, "uid-3"))
    assert ev["rrule"].to_ical().decode() == "FREQ=WEEKLY;BYDAY=MO,WE"
    assert str(ev["description"]) == "room 4\nbring laptop"


def test_ics_without_notes_has_no_description():
    assert "DESCRIPTION" not in vevent(sync.to_ics(timed_row(), "uid-4"))


# ---------- push ----------

def test_push_new_event_creates_it(db):
    cloud = FakeCloud()
    with db() as s:
        row = timed_row(needs_push=True)
        s.add(row)
        s.flush()
        sync.push_event(s, row, cloud, CAL_URL)
        assert cloud.puts[0]["url"] == f"{CAL_URL}talkendar-{row.id}.ics"
        assert cloud.puts[0]["etag"] is None  # create only: If-None-Match: *
        assert (row.icloud_uid, row.icloud_href, row.icloud_etag) == (f"talkendar-{row.id}", cloud.puts[0]["url"], '"etag-1"')
        assert (row.needs_push, row.push_error) == (False, None)


def test_push_update_sends_last_known_etag(db):
    cloud = FakeCloud(put_status=204)
    with db() as s:
        row = timed_row(icloud_uid="abc", icloud_href=f"{CAL_URL}abc.ics", icloud_etag='"old"', needs_push=True)
        s.add(row)
        s.flush()
        sync.push_event(s, row, cloud, CAL_URL)
        assert cloud.puts[0] == {"url": f"{CAL_URL}abc.ics", "ics": cloud.puts[0]["ics"], "etag": '"old"'}
        assert vevent(cloud.puts[0]["ics"])["uid"] == "abc"  # keeps the iPhone's UID
        assert row.icloud_etag == '"etag-1"' and row.needs_push is False


def test_push_conflict_keeps_row_pending(db):
    cloud = FakeCloud(put_status=412)
    with db() as s:
        row = timed_row(icloud_uid="abc", icloud_href=f"{CAL_URL}abc.ics", icloud_etag='"old"', needs_push=True)
        s.add(row)
        s.flush()
        sync.push_event(s, row, cloud, CAL_URL)
        assert row.needs_push is True and row.icloud_etag == '"old"'
        assert "changed on the iPhone" in row.push_error


def test_push_failure_keeps_row_and_records_error(db):
    with db() as s:
        row = timed_row(needs_push=True)
        s.add(row)
        s.flush()
        sync.push_event(s, row, FakeCloud(fail=True), CAL_URL)
        assert row.needs_push is True and "unreachable" in row.push_error and row.icloud_href is None


def test_push_server_error_recorded(db):
    with db() as s:
        row = timed_row(needs_push=True)
        s.add(row)
        s.flush()
        sync.push_event(s, row, FakeCloud(put_status=500), CAL_URL)
        assert row.needs_push is True and row.push_error == "iCloud answered 500"


def test_push_delete_removes_row_after_icloud_delete(db):
    cloud = FakeCloud()
    with db() as s:
        row = timed_row(icloud_uid="abc", icloud_href=f"{CAL_URL}abc.ics", icloud_etag='"e"',
                        deleted_at=datetime.now(UTC), needs_push=True)
        s.add(row)
        s.flush()
        sync.push_event(s, row, cloud, CAL_URL)
        s.flush()
        assert cloud.deletes == [{"url": f"{CAL_URL}abc.ics", "etag": '"e"'}]
        assert s.scalars(select(Event)).all() == []


@pytest.mark.parametrize("status", [404, 410])
def test_push_delete_already_gone_on_icloud_is_fine(db, status):
    with db() as s:
        row = timed_row(icloud_href=f"{CAL_URL}abc.ics", icloud_etag='"e"', deleted_at=datetime.now(UTC), needs_push=True)
        s.add(row)
        s.flush()
        sync.push_event(s, row, FakeCloud(delete_status=status), CAL_URL)
        s.flush()
        assert s.scalars(select(Event)).all() == []


def test_push_delete_conflict_keeps_row(db):
    with db() as s:
        row = timed_row(icloud_href=f"{CAL_URL}abc.ics", icloud_etag='"e"', deleted_at=datetime.now(UTC), needs_push=True)
        s.add(row)
        s.flush()
        sync.push_event(s, row, FakeCloud(delete_status=412), CAL_URL)
        s.flush()
        assert s.scalars(select(Event)).one().needs_push is True


def test_delete_of_never_pushed_event_needs_no_icloud_call(db):
    cloud = FakeCloud()
    with db() as s:
        row = timed_row(deleted_at=datetime.now(UTC), needs_push=True)
        s.add(row)
        s.flush()
        sync.push_event(s, row, cloud, CAL_URL)
        s.flush()
        assert cloud.deletes == [] and s.scalars(select(Event)).all() == []


def test_tasks_are_never_pushed(db):
    cloud = FakeCloud()
    with db() as s:
        row = Event(user_id=OWNER, kind="task", title="pay rent", due_date=date(2026, 12, 11))
        s.add(row)
        s.flush()
        sync.push_event(s, row, cloud, CAL_URL)
        assert cloud.puts == [] and row.needs_push is False


# ---------- calendars ----------

def test_refresh_calendars_stores_them_and_picks_default(db):
    with db() as s:
        sync.refresh_calendars(s, OWNER, FakeCloud())
        sync.refresh_calendars(s, OWNER, FakeCloud())  # idempotent
        cals = s.scalars(select(Calendar).order_by(Calendar.name)).all()
        assert [(c.name, c.is_default) for c in cals] == [("ที่ทำงาน", False), ("ปฏิทิน", True)]
        assert all(c.user_id == OWNER for c in cals)


def test_refresh_keeps_users_default_choice(db):
    with db() as s:
        sync.refresh_calendars(s, OWNER, FakeCloud())
        for c in s.scalars(select(Calendar)):
            c.is_default = c.name == "ที่ทำงาน"
        sync.refresh_calendars(s, OWNER, FakeCloud())
        assert s.scalar(select(Calendar.name).where(Calendar.is_default)) == "ที่ทำงาน"


def test_refresh_without_standard_calendar_picks_first(db):
    cloud = FakeCloud()
    cloud.calendars = [("Work", CAL_URL + "w/"), ("Home", CAL_URL + "h/")]
    with db() as s:
        sync.refresh_calendars(s, OWNER, cloud)
        assert s.scalar(select(Calendar.name).where(Calendar.is_default)) == "Work"


# ---------- through the API ----------

@pytest.fixture
def cloud():
    fake = FakeCloud()
    app.state.icloud = lambda base_url: fake
    yield fake
    app.state.icloud = None


def body(**kw):
    return {"kind": "event", "title": "meeting", "all_day": False,
            "start": "2026-12-23T07:00:00Z", "end": "2026-12-23T08:00:00Z", **kw}


def test_api_refresh_and_list_calendars(authed, cloud):
    r = authed.post("/api/calendars/refresh")
    assert r.status_code == 200, r.text
    cals = authed.get("/api/calendars").json()["items"]
    assert [(c["name"], c["is_default"]) for c in cals] == [("ที่ทำงาน", False), ("ปฏิทิน", True)]


def test_api_refresh_reports_skipped_calendars(authed, cloud):
    cloud.calendars = cloud.calendars[1:]
    cloud.errors = ["ที่ทำงาน: TimeoutError"]
    r = authed.post("/api/calendars/refresh").json()
    assert [c["name"] for c in r["items"]] == ["ปฏิทิน"] and r["skipped"] == ["ที่ทำงาน: TimeoutError"]


def test_api_set_default_calendar(authed, cloud):
    authed.post("/api/calendars/refresh")
    work = next(c for c in authed.get("/api/calendars").json()["items"] if c["name"] == "ที่ทำงาน")
    assert authed.patch(f"/api/calendars/{work['id']}", json={"is_default": True}).status_code == 200
    assert [c["name"] for c in authed.get("/api/calendars").json()["items"] if c["is_default"]] == ["ที่ทำงาน"]


def test_api_create_pushes_to_default_calendar(authed, cloud):
    authed.post("/api/calendars/refresh")
    r = authed.post("/api/events", json=body())
    assert r.status_code == 201 and r.json()["synced"] is True
    assert cloud.puts[0]["url"].startswith(CAL_URL)


def test_api_create_in_chosen_calendar(authed, cloud):
    authed.post("/api/calendars/refresh")
    work = next(c for c in authed.get("/api/calendars").json()["items"] if c["name"] == "ที่ทำงาน")
    authed.post("/api/events", json=body(calendar_id=work["id"]))
    assert "/work/" in cloud.puts[0]["url"]


def test_api_create_when_icloud_down_still_saves(authed, cloud):
    authed.post("/api/calendars/refresh")
    cloud.fail = True
    r = authed.post("/api/events", json=body())
    assert r.status_code == 201 and r.json()["synced"] is False and "unreachable" in r.json()["sync_error"]
    assert len(authed.get("/api/events", params={"from": "2026-12-01", "to": "2027-01-01"}).json()["items"]) == 1


def test_api_update_and_delete_push(authed, cloud):
    authed.post("/api/calendars/refresh")
    e = authed.post("/api/events", json=body()).json()
    authed.patch(f"/api/events/{e['id']}", json={"title": "moved"})
    assert vevent(cloud.puts[1]["ics"])["summary"] == "moved" and cloud.puts[1]["etag"] == '"etag-1"'
    assert authed.delete(f"/api/events/{e['id']}").status_code == 204
    assert cloud.deletes[0]["etag"] == '"etag-2"'


def test_api_without_calendars_keeps_event_local(authed, cloud):
    r = authed.post("/api/events", json=body())
    assert r.status_code == 201 and r.json()["synced"] is True and r.json()["calendar_id"] is None
    assert cloud.puts == []


def test_api_tasks_not_pushed(authed, cloud):
    authed.post("/api/calendars/refresh")
    authed.post("/api/events", json={"kind": "task", "title": "pay rent", "due": "2026-12-11"})
    assert cloud.puts == []


def test_api_calendar_of_other_user_rejected(authed, cloud, db):
    with db() as s:
        from api.models import User
        other = User(id=uuid.uuid4())
        s.add(other)
        s.flush()
        cal = Calendar(user_id=other.id, name="theirs", icloud_url=CAL_URL + "x/")
        s.add(cal)
        s.commit()
        cal_id = str(cal.id)
    assert authed.post("/api/events", json=body(calendar_id=cal_id)).status_code == 422
    assert authed.patch(f"/api/calendars/{cal_id}", json={"is_default": True}).status_code == 404


def test_refresh_stores_calendar_colors(authed, cloud):
    cloud.calendars = [("ที่ทำงาน", CAL_URL + "w/", "#CC73E1FF"), ("ปฏิทิน", CAL_URL, None)]
    items = authed.post("/api/calendars/refresh").json()["items"]
    assert {c["name"]: c["color"] for c in items} == {"ที่ทำงาน": "#CC73E1", "ปฏิทิน": None}
