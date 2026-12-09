import uuid
from datetime import date, datetime, timedelta, timezone

import pytest
from sqlalchemy import select

from api.index import app
from api.models import Calendar, Event
from api.services import caldav_sync as sync
from tests.conftest import OWNER

UTC = timezone.utc
HOST = "https://p51-caldav.icloud.com:443"
WORK = f"{HOST}/123/calendars/work/"
HOME = f"{HOST}/123/calendars/home/"


def ics(uid, summary="meeting", extra="", start="DTSTART;TZID=Asia/Bangkok:20261223T140000",
        end="DTEND;TZID=Asia/Bangkok:20261223T150000", modified="20261209T030000Z", more_components=""):
    lines = [l for l in [start, end, extra] if l]
    return ("BEGIN:VCALENDAR\r\nVERSION:2.0\r\nPRODID:-//Apple Inc.//iPhone//EN\r\nBEGIN:VEVENT\r\n"
            f"UID:{uid}\r\nSUMMARY:{summary}\r\nDTSTAMP:20261209T030000Z\r\nLAST-MODIFIED:{modified}\r\n"
            + "".join(l + "\r\n" for l in lines) + "END:VEVENT\r\n" + more_components + "END:VCALENDAR\r\n")


class FakeRemote:
    """A tiny CalDAV server: per-calendar objects with etags and a change log for sync tokens."""

    def __init__(self):
        self.objects = {WORK: {}, HOME: {}}  # url -> {href: (etag, ics)}
        self.log = {WORK: [], HOME: []}  # url -> [(href, deleted?)]
        self.puts, self.deletes, self.fetches = [], [], []
        self.forget_tokens = False
        self.n = 0

    # test helpers
    def add(self, cal, uid, data):
        self.n += 1
        href = f"{cal}{uid}.ics"
        self.objects[cal][href] = (f'"e{self.n}"', data)
        self.log[cal].append((href, False))
        return href

    def remove(self, cal, href):
        del self.objects[cal][href]
        self.log[cal].append((href, True))

    # cloud interface
    def changes(self, url, token):
        if token is None or self.forget_tokens:
            items = [(h, e) for h, (e, _) in self.objects[url].items()]
            return items, [], str(len(self.log[url])), True
        since = self.log[url][int(token):]
        changed = {h for h, gone in since if not gone and h in self.objects[url]}
        deleted = {h for h, gone in since if gone and h not in self.objects[url]}
        return ([(h, self.objects[url][h][0]) for h in sorted(changed)], sorted(deleted), str(len(self.log[url])), False)

    def fetch(self, url, hrefs):
        self.fetches.append(list(hrefs))
        return [(h, *self.objects[url][h]) for h in hrefs if h in self.objects[url]]

    def put(self, url, data, etag):
        cal = next(c for c in self.objects if url.startswith(c))
        current = self.objects[cal].get(url)
        if (etag is None and current) or (etag is not None and (not current or current[0] != etag)):
            return 412, None
        self.n += 1
        self.objects[cal][url] = (f'"e{self.n}"', data)
        self.log[cal].append((url, False))
        self.puts.append(url)
        return 204, f'"e{self.n}"'

    def delete(self, url, etag):
        cal = next(c for c in self.objects if url.startswith(c))
        self.deletes.append(url)
        if url in self.objects[cal]:
            self.remove(cal, url)
        return 204

    def discover(self):
        return [("ที่ทำงาน", WORK), ("บ้าน", HOME)], []


@pytest.fixture
def remote(db):
    fake = FakeRemote()
    with db() as s:
        from api.services.owner import ensure_owner
        ensure_owner(s)
        sync.refresh_calendars(s, OWNER, fake)
        s.commit()
    return fake


def pull(db, remote, **kw):
    with db() as s:
        result = sync.pull(s, OWNER, lambda base: remote, **kw)
        s.commit()
        return result


def rows(db):
    with db() as s:
        return {r.title: r for r in s.scalars(select(Event).order_by(Event.title))}


def cal_id(db, url):
    with db() as s:
        return s.scalar(select(Calendar.id).where(Calendar.icloud_url == url))


# ---------- import ----------

def test_first_sync_imports_everything(db, remote):
    remote.add(WORK, "a", ics("a", "standup"))
    remote.add(HOME, "b", ics("b", "trip", start="DTSTART;VALUE=DATE:20261224", end="DTEND;VALUE=DATE:20261226"))
    r = pull(db, remote)
    assert (r["changed"], r["deleted"], r["more"]) == (2, 0, False)
    got = rows(db)
    a, b = got["standup"], got["trip"]
    assert (a.all_day, sync.utc(a.start_at), sync.utc(a.end_at)) == (
        False, datetime(2026, 12, 23, 7, tzinfo=UTC), datetime(2026, 12, 23, 8, tzinfo=UTC))
    assert (a.timezone, a.icloud_uid, a.icloud_href, a.icloud_etag) == ("Asia/Bangkok", "a", f"{WORK}a.ics", '"e1"')
    assert a.calendar_id == cal_id(db, WORK) and a.needs_push is False and a.user_id == OWNER
    assert (b.all_day, b.start_date, b.end_date) == (True, date(2026, 12, 24), date(2026, 12, 26))


def test_imported_fields(db, remote):
    remote.add(WORK, "c", ics("c", "ประชุม", extra="DESCRIPTION:room 4\r\nRRULE:FREQ=WEEKLY;BYDAY=MO,WE"))
    pull(db, remote)
    c = rows(db)["ประชุม"]
    assert (c.notes, c.rrule, c.edit_blocked) == ("room 4", "FREQ=WEEKLY;BYDAY=MO,WE", None)


def test_sync_token_saved_and_nothing_refetched(db, remote):
    remote.add(WORK, "a", ics("a"))
    pull(db, remote)
    remote.fetches.clear()
    r = pull(db, remote)
    assert (r["changed"], remote.fetches) == (0, [])


def test_floating_time_uses_user_timezone(db, remote):
    remote.add(WORK, "f", ics("f", "floating", start="DTSTART:20261223T140000", end="DTEND:20261223T150000"))
    pull(db, remote)
    assert sync.utc(rows(db)["floating"].start_at) == datetime(2026, 12, 23, 7, tzinfo=UTC)


def test_utc_times(db, remote):
    remote.add(WORK, "u", ics("u", "utc", start="DTSTART:20261223T070000Z", end="DTEND:20261223T080000Z"))
    pull(db, remote)
    assert sync.utc(rows(db)["utc"].start_at) == datetime(2026, 12, 23, 7, tzinfo=UTC)


def test_duration_instead_of_dtend(db, remote):
    remote.add(WORK, "d", ics("d", "dur", end="DURATION:PT90M"))
    pull(db, remote)
    r = rows(db)["dur"]
    assert sync.utc(r.end_at) - sync.utc(r.start_at) == timedelta(minutes=90)


def test_missing_end_defaults(db, remote):
    remote.add(WORK, "t", ics("t", "timed", end=""))
    remote.add(WORK, "d", ics("d", "day", start="DTSTART;VALUE=DATE:20261224", end=""))
    pull(db, remote)
    got = rows(db)
    assert got["timed"].end_at == got["timed"].start_at
    assert got["day"].end_date == date(2026, 12, 25)


def test_missing_title(db, remote):
    remote.add(WORK, "n", ics("n").replace("SUMMARY:meeting\r\n", ""))
    pull(db, remote)
    assert "(no title)" in rows(db)


def test_tasks_and_other_components_skipped(db, remote):
    todo = ("BEGIN:VCALENDAR\r\nVERSION:2.0\r\nBEGIN:VTODO\r\nUID:x\r\nSUMMARY:todo\r\nDTSTAMP:20261209T030000Z\r\n"
            "END:VTODO\r\nEND:VCALENDAR\r\n")
    remote.add(WORK, "x", todo)
    r = pull(db, remote)
    assert rows(db) == {} and r["changed"] == 0


# ---------- exceptions are imported read-only ----------

def test_exdate_makes_event_read_only(db, remote, authed):
    remote.add(WORK, "r", ics("r", "yoga", extra="RRULE:FREQ=WEEKLY\r\nEXDATE;TZID=Asia/Bangkok:20261230T140000"))
    pull(db, remote)
    row = rows(db)["yoga"]
    assert row.rrule == "FREQ=WEEKLY" and "iPhone" in row.edit_blocked
    assert authed.patch(f"/api/events/{row.id}", json={"title": "x"}).status_code == 422
    assert authed.delete(f"/api/events/{row.id}").status_code == 204  # deleting the whole series is fine


def test_moved_occurrence_makes_event_read_only(db, remote):
    override = ("BEGIN:VEVENT\r\nUID:m\r\nRECURRENCE-ID;TZID=Asia/Bangkok:20261230T140000\r\n"
                "DTSTART;TZID=Asia/Bangkok:20261231T140000\r\nDTEND;TZID=Asia/Bangkok:20261231T150000\r\n"
                "SUMMARY:yoga moved\r\nDTSTAMP:20261209T030000Z\r\nEND:VEVENT\r\n")
    remote.add(WORK, "m", ics("m", "yoga", extra="RRULE:FREQ=WEEKLY", more_components=override))
    pull(db, remote)
    got = rows(db)
    assert list(got) == ["yoga"] and got["yoga"].edit_blocked


def test_unsupported_rrule_imported_read_only_without_breaking_listing(db, remote, authed):
    remote.add(WORK, "w", ics("w", "weird", extra="RRULE:FREQ=WEEKLY;X-APPLE-THING=1"))
    pull(db, remote)
    assert rows(db)["weird"].edit_blocked
    assert authed.get("/api/events", params={"from": "2026-12-01", "to": "2027-01-01"}).status_code == 200


# ---------- changes ----------

def test_remote_update_applied(db, remote):
    href = remote.add(WORK, "a", ics("a", "v1"))
    pull(db, remote)
    remote.objects[WORK][href] = ('"e99"', ics("a", "v2"))
    remote.log[WORK].append((href, False))
    r = pull(db, remote)
    assert r["changed"] == 1 and list(rows(db)) == ["v2"] and rows(db)["v2"].icloud_etag == '"e99"'


def test_remote_delete_applied(db, remote):
    href = remote.add(WORK, "a", ics("a"))
    pull(db, remote)
    remote.remove(WORK, href)
    r = pull(db, remote)
    assert r["deleted"] == 1 and rows(db) == {}


def test_echo_of_own_push_not_refetched(db, remote, authed):
    app.state.icloud = lambda base: remote
    pull(db, remote)
    e = authed.post("/api/events", json={"kind": "event", "title": "mine", "all_day": False,
                                         "start": "2026-12-23T07:00:00Z", "end": "2026-12-23T08:00:00Z",
                                         "calendar_id": str(cal_id(db, WORK))})
    assert e.json()["synced"] is True
    app.state.icloud = None
    remote.fetches.clear()
    r = pull(db, remote)
    assert r["changed"] == 0 and remote.fetches == []


def test_forgotten_token_does_full_resync_and_removes_missing(db, remote):
    remote.add(WORK, "a", ics("a", "keep"))
    gone = remote.add(WORK, "b", ics("b", "gone"))
    pull(db, remote)
    del remote.objects[WORK][gone]  # deleted while our token was lost
    remote.forget_tokens = True
    pull(db, remote)
    assert list(rows(db)) == ["keep"]


def test_full_resync_keeps_local_events_not_yet_pushed(db, remote):
    pull(db, remote)
    with db() as s:
        s.add(Event(user_id=OWNER, kind="event", title="local new", all_day=True, start_date=date(2026, 12, 23),
                    end_date=date(2026, 12, 24), calendar_id=cal_id(db, WORK), needs_push=True))
        s.commit()
    remote.forget_tokens = True
    remote.put = lambda *a: (503, None)  # push fails, so it stays local-only
    pull(db, remote)
    assert "local new" in rows(db)


# ---------- conflicts ----------

def _local_edit(db, title, updated_at):
    with db() as s:
        row = s.scalars(select(Event)).one()
        row.title, row.needs_push, row.updated_at = title, True, updated_at
        s.commit()


def test_conflict_local_newer_wins_and_is_pushed(db, remote):
    href = remote.add(WORK, "a", ics("a", "v1"))
    pull(db, remote)
    remote.objects[WORK][href] = ('"e50"', ics("a", "iphone edit", modified="20261209T040000Z"))
    remote.log[WORK].append((href, False))
    _local_edit(db, "talkendar edit", datetime(2026, 12, 9, 5, tzinfo=UTC))
    pull(db, remote)
    assert list(rows(db)) == ["talkendar edit"] and rows(db)["talkendar edit"].needs_push is False
    assert "talkendar edit" in remote.objects[WORK][href][1]


def test_conflict_remote_newer_wins(db, remote):
    href = remote.add(WORK, "a", ics("a", "v1"))
    pull(db, remote)
    remote.objects[WORK][href] = ('"e50"', ics("a", "iphone edit", modified="20261209T060000Z"))
    remote.log[WORK].append((href, False))
    _local_edit(db, "talkendar edit", datetime(2026, 12, 9, 5, tzinfo=UTC))
    pull(db, remote)
    got = rows(db)
    assert list(got) == ["iphone edit"] and got["iphone edit"].needs_push is False and remote.puts == []


# ---------- pending pushes and budget ----------

def test_sync_pushes_pending_local_changes(db, remote):
    pull(db, remote)
    with db() as s:
        s.add(Event(user_id=OWNER, kind="event", title="offline", all_day=True, start_date=date(2026, 12, 23),
                    end_date=date(2026, 12, 24), calendar_id=cal_id(db, HOME), needs_push=True))
        s.commit()
    r = pull(db, remote)
    assert r["pushed"] == 1 and rows(db)["offline"].needs_push is False and len(remote.puts) == 1


def test_budget_exhausted_returns_more_and_resumes(db, remote):
    for i in range(5):
        remote.add(WORK, f"a{i}", ics(f"a{i}", f"e{i}"))
    ticks = iter(range(100))
    r = pull(db, remote, budget_s=1.5, clock=lambda: next(ticks), batch=2)
    assert r["more"] is True and 0 < len(rows(db)) < 5
    r = pull(db, remote)
    assert r["more"] is False and len(rows(db)) == 5


def test_fetch_in_batches(db, remote):
    for i in range(5):
        remote.add(WORK, f"a{i}", ics(f"a{i}", f"e{i}"))
    pull(db, remote, batch=2)
    assert [len(f) for f in remote.fetches] == [2, 2, 1]


# ---------- API ----------

def test_api_sync(authed, db, remote):
    app.state.icloud = lambda base: remote
    try:
        remote.add(WORK, "a", ics("a", "standup"))
        r = authed.post("/api/sync")
        assert r.status_code == 200 and r.json()["changed"] == 1 and r.json()["more"] is False
        items = authed.get("/api/events", params={"from": "2026-12-01", "to": "2027-01-01"}).json()["items"]
        assert [i["title"] for i in items] == ["standup"]
    finally:
        app.state.icloud = None


def test_api_sync_requires_login(client):
    assert client.post("/api/sync").status_code == 401


def test_api_sync_without_icloud(authed, monkeypatch):
    monkeypatch.delenv("ICLOUD_USERNAME", raising=False)
    monkeypatch.delenv("ICLOUD_APP_PASSWORD", raising=False)
    assert authed.post("/api/sync").status_code == 503
