"""iCloud CalDAV: event row -> iCalendar, push on save, calendar discovery.

`cloud` objects have put(url, ics, etag) -> (status, etag), delete(url, etag) -> status and
discover() -> ([(name, url, color)], [problem]). ICloud below is the real one; tests pass a fake.
etag=None on put means "create only" (If-None-Match: *); otherwise If-Match, so an event changed on
the iPhone since our last sync is never overwritten blindly (iCloud answers 412; the pull resolves it).
"""
import os
import re
import uuid
from datetime import datetime, timezone
from urllib.parse import urlsplit
from zoneinfo import ZoneInfo

from icalendar import Calendar as ICal
from icalendar import Event as IEvent
from icalendar import vRecur
from sqlalchemy import select
from sqlalchemy.orm import Session

from api.models import Calendar, Event
from api.services.events import utc

ICLOUD_URL = "https://caldav.icloud.com"
STANDARD_CALENDAR_NAMES = ("ปฏิทิน", "Calendar")  # the iPhone's own default calendar
CONFLICT = "changed on the iPhone since the last sync; the next sync will resolve it"


# ---------- event -> iCalendar ----------

def to_ics(row: Event, uid: str) -> str:
    cal = ICal()
    cal.add("prodid", "-//Talkendar//EN")
    cal.add("version", "2.0")
    ev = IEvent()
    ev.add("uid", uid)
    ev.add("dtstamp", datetime.now(timezone.utc))
    ev.add("summary", row.title)
    if row.notes:
        ev.add("description", row.notes)
    if row.all_day:
        ev.add("dtstart", row.start_date)
        ev.add("dtend", row.end_date)
    else:
        tz = ZoneInfo(row.timezone)  # local wall time + TZID keeps repeats right across DST
        ev.add("dtstart", utc(row.start_at).astimezone(tz))
        ev.add("dtend", utc(row.end_at).astimezone(tz))
    if row.rrule:
        ev.add("rrule", vRecur.from_ical(row.rrule))
    cal.add_component(ev)
    cal.add_missing_timezones()
    return cal.to_ical().decode()


# ---------- push ----------

def push_event(session: Session, row: Event, cloud, calendar_url: str | None) -> None:
    """Send one local change to iCloud. Never raises: failures stay on the row (needs_push, push_error)."""
    if row.kind != "event":
        return
    try:
        if row.deleted_at is not None:
            _push_delete(session, row, cloud)
        else:
            _push_put(row, cloud, calendar_url)
    except Exception as e:  # network, auth, timeouts: keep the local change, retry on next sync
        row.needs_push, row.push_error = True, f"{type(e).__name__}: {e}"[:500]


def _push_delete(session: Session, row: Event, cloud) -> None:
    if not row.icloud_href:
        session.delete(row)
        return
    status = cloud.delete(row.icloud_href, row.icloud_etag)
    if status < 300 or status in (404, 410):
        session.delete(row)
    else:
        row.needs_push, row.push_error = True, CONFLICT if status == 412 else f"iCloud answered {status}"


def _push_put(row: Event, cloud, calendar_url: str | None) -> None:
    uid = row.icloud_uid or f"talkendar-{row.id}"
    if row.icloud_href:
        href, etag = row.icloud_href, row.icloud_etag
    elif calendar_url:
        href, etag = f"{calendar_url.rstrip('/')}/{uid}.ics", None
    else:
        return  # local-only event
    status, new_etag = cloud.put(href, to_ics(row, uid), etag)
    if status < 300:
        row.icloud_uid, row.icloud_href, row.icloud_etag = uid, href, new_etag
        row.needs_push, row.push_error = False, None
    else:
        row.needs_push, row.push_error = True, CONFLICT if status == 412 else f"iCloud answered {status}"


# ---------- calendars ----------

def refresh_calendars(session: Session, user_id: uuid.UUID, cloud) -> list[str]:
    """Store the account's event calendars (full URLs on its own iCloud host). Keeps the chosen default.
    Returns calendars that could not be read (they are kept as they were, never silently dropped)."""
    existing = {c.icloud_url: c for c in session.scalars(select(Calendar).where(Calendar.user_id == user_id))}
    found = []
    calendars, problems = cloud.discover()
    for name, url, *rest in calendars:
        cal = existing.get(url)
        if cal is None:
            cal = Calendar(user_id=user_id, name=name, icloud_url=url)
            session.add(cal)
        cal.name = name
        if rest and rest[0]:
            cal.color = rest[0][:7]  # iCloud gives #RRGGBBAA; keep #RRGGBB
        found.append(cal)
    if found and not any(c.is_default for c in [*existing.values(), *found]):
        standard = [c for c in found if c.name in STANDARD_CALENDAR_NAMES]
        (standard or found)[0].is_default = True
    session.flush()
    return problems


# ---------- the real iCloud ----------

def credentials() -> tuple[str, str] | None:
    user = os.environ.get("ICLOUD_USERNAME", "").strip().strip('"')
    password = os.environ.get("ICLOUD_APP_PASSWORD", "").strip().strip('"')
    return (user, password) if user and password else None


def base_of(url: str) -> str:
    u = urlsplit(url)
    return f"{u.scheme}://{u.netloc}"


class ICloud:
    def __init__(self, base_url: str = ICLOUD_URL):
        from caldav import DAVClient  # imported lazily: tests never need it

        creds = credentials()
        if creds is None:
            raise RuntimeError("ICLOUD_USERNAME / ICLOUD_APP_PASSWORD are not set")
        self.client = DAVClient(url=base_url, username=creds[0], password=creds[1], timeout=15)

    def put(self, url: str, ics: str, etag: str | None) -> tuple[int, str | None]:
        headers = {"Content-Type": "text/calendar; charset=utf-8"}
        headers.update({"If-Match": etag} if etag else {"If-None-Match": "*"})
        r = self.client.put(url, ics, headers)
        new_etag = r.headers.get("ETag") or r.headers.get("etag")
        if r.status < 300 and not new_etag:
            new_etag = self._etag(url)
        return r.status, new_etag

    def delete(self, url: str, etag: str | None) -> int:
        return self.client.delete(url, {"If-Match": etag} if etag else {}).status

    def discover(self) -> tuple[list[tuple[str, str]], list[str]]:
        out, problems = [], []
        for cal in self.client.get_principal().get_calendars():
            for attempt in (1, 2):  # iCloud sometimes fails one calendar once; try again
                try:
                    if "VEVENT" in cal.get_supported_components():
                        out.append((cal.get_display_name(), str(cal.url), self._color(cal)))
                    break
                except Exception as e:
                    if attempt == 2:
                        problems.append(f"{str(cal.url).rstrip('/').rsplit('/', 1)[-1]}: {type(e).__name__}")
        return out, problems

    def changes(self, url: str, token: str | None) -> tuple[list[tuple[str, str | None]], list[str], str, bool]:
        """(changed [(href, etag)], deleted [href], new token, full). Lists only; no event data."""
        cal = self.client.calendar(url=url)
        full = token is None
        try:
            if token:
                res = cal.get_objects_by_sync_token(sync_token=token, load_objects=False, disable_fallback=True)
            else:
                res = cal.get_objects_by_sync_token(load_objects=False)
        except Exception:
            if full:
                raise
            res, full = cal.get_objects_by_sync_token(load_objects=False), True  # token no longer valid
        items = [(str(o.url), (o.props or {}).get("{DAV:}getetag")) for o in res.objects]
        return items, [str(u) for u in res.deleted_urls], res.sync_token, full

    def fetch(self, url: str, hrefs: list[str]) -> list[tuple[str, str | None, str]]:
        """One REPORT for many events (~1 s for 150 on iCloud)."""
        from caldav.lib.url import URL

        objs = self.client.calendar(url=url).calendar_multiget([URL.objectify(h) for h in hrefs])
        return [(str(o.url), (o.props or {}).get("{DAV:}getetag"), o.data) for o in objs]

    @staticmethod
    def _color(cal) -> str | None:
        try:
            from caldav.elements.ical import CalendarColor

            value = cal.get_property(CalendarColor())
            return value if value and value.startswith("#") else None
        except Exception:
            return None  # a missing color is not worth failing discovery

    def _etag(self, url: str) -> str | None:
        body = '<?xml version="1.0"?><d:propfind xmlns:d="DAV:"><d:prop><d:getetag/></d:prop></d:propfind>'
        r = self.client.request(url, "PROPFIND", body, {"Depth": "0", "Content-Type": "application/xml"})
        m = re.search(r"<[^>]*getetag[^>]*>([^<]+)<", r.raw if isinstance(r.raw, str) else r.raw.decode())
        return m.group(1) if m else None


# ---------- pull ----------

READ_ONLY_EXCEPTIONS = "has changed or deleted occurrences made on the iPhone; edit it there for now"
READ_ONLY_RRULE = "uses a repeat rule Talkendar can't read yet; edit it on the iPhone"


def _path(href: str) -> str:
    return urlsplit(href).path


def from_vevent(ev, default_tz: str) -> tuple[dict, str | None]:
    """iCalendar VEVENT -> Event column values, plus a reason to block edits (or None)."""
    from datetime import date as date_t
    from datetime import time, timedelta

    from api.services import events as evs

    blocked = None
    cols = {"kind": "event", "title": (str(ev.get("summary") or "").strip() or "(no title)")[:evs.MAX_TITLE],
            "notes": str(ev["description"]) if ev.get("description") else None,
            "start_at": None, "end_at": None, "start_date": None, "end_date": None, "rrule": None}
    start = ev["dtstart"].dt
    end = ev["dtend"].dt if ev.get("dtend") else None
    duration = ev["duration"].dt if ev.get("duration") else None

    if not isinstance(start, datetime):  # all-day
        if isinstance(end, datetime):
            end = end.date()
        end = end or (start + duration if duration else start + timedelta(days=1))
        if end <= start:
            end = start + timedelta(days=1)
        cols.update(all_day=True, start_date=start, end_date=end, timezone=default_tz)
        rule_start = datetime.combine(start, time())
    else:
        tz_name = getattr(start.tzinfo, "key", None) if start.tzinfo else None
        try:
            ZoneInfo(tz_name) if tz_name else None
        except Exception:
            tz_name = None
        tz_name = tz_name or default_tz
        if start.tzinfo is None:  # floating time: the user's timezone
            start = start.replace(tzinfo=ZoneInfo(default_tz))
        if isinstance(end, datetime):
            end = end if end.tzinfo else end.replace(tzinfo=start.tzinfo)
        else:
            end = start + duration if duration else start
        cols.update(all_day=False, start_at=start.astimezone(timezone.utc),
                    end_at=max(end, start).astimezone(timezone.utc), timezone=tz_name)
        rule_start = start.astimezone(ZoneInfo(tz_name))

    if ev.get("rrule"):
        rrule = ev["rrule"].to_ical().decode()
        try:
            evs._rule(rrule, rule_start)
            cols["rrule"] = rrule
        except evs.Invalid:
            blocked = READ_ONLY_RRULE  # shown as a single event; never rewritten
    if ev.get("exdate") or ev.get("rdate"):
        blocked = READ_ONLY_EXCEPTIONS
    return cols, blocked


def _modified(ev) -> datetime | None:
    for key in ("last-modified", "dtstamp"):
        if ev.get(key):
            return utc(ev[key].dt)
    return None


def _apply_remote(session: Session, user_id, cal: Calendar, by_path: dict, by_uid: dict, href: str,
                  etag: str | None, data: str, default_tz: str) -> bool:
    try:
        vevents = [c for c in ICal.from_ical(data).walk() if c.name == "VEVENT"]
    except Exception:
        return False
    master = next((v for v in vevents if not v.get("recurrence-id")), None)
    if master is None or not master.get("dtstart"):
        return False
    uid = str(master.get("uid") or href)
    row = by_path.get(_path(href)) or by_uid.get(uid)

    if row is not None and row.needs_push:  # both sides changed: newest wins
        remote_mod, local_mod = _modified(master), utc(row.updated_at)
        if row.deleted_at is not None or (remote_mod and local_mod and local_mod > remote_mod):
            row.icloud_href, row.icloud_etag = href, etag  # our push will overwrite this version
            return False

    cols, blocked = from_vevent(master, default_tz)
    if len(vevents) > 1:
        blocked = READ_ONLY_EXCEPTIONS
    if row is None:
        row = Event(user_id=user_id)
        session.add(row)
    for key, value in cols.items():
        setattr(row, key, value)
    row.calendar_id, row.icloud_uid, row.icloud_href, row.icloud_etag = cal.id, uid, href, etag
    row.needs_push, row.push_error, row.edit_blocked, row.deleted_at = False, None, blocked, None
    by_path[_path(href)] = row
    by_uid[uid] = row
    return True


def pull(session: Session, user_id: uuid.UUID, cloud_for_base, budget_s: float = 8.0, clock=None,
         batch: int = 100) -> dict:
    """Bring iCloud changes in (per calendar, since its sync token), then push pending local changes.
    Stops before the budget; returns more=True so the client calls again. A calendar's token is saved
    only when all its changes are in, so an interrupted run resumes safely (already-current rows are
    skipped by etag)."""
    import time as _time

    from api.models import User

    clock = clock or _time.monotonic
    deadline = clock() + budget_s
    out = {"changed": 0, "deleted": 0, "pushed": 0, "more": False, "errors": []}
    user = session.get(User, user_id)
    default_tz = user.timezone if user else "Asia/Bangkok"
    clouds: dict[str, object] = {}

    def cloud(url: str):
        base = base_of(url)
        if base not in clouds:
            clouds[base] = cloud_for_base(base)
        return clouds[base]

    cals = session.scalars(select(Calendar).where(Calendar.user_id == user_id, Calendar.icloud_url.is_not(None))).all()
    # one query for all synced rows (not one per incoming event)
    synced = session.scalars(select(Event).where(Event.user_id == user_id, Event.icloud_uid.is_not(None))).all()
    by_uid = {r.icloud_uid: r for r in synced}
    fetched_any = False
    for cal in cals:
        if fetched_any and clock() >= deadline:  # always make some progress per call
            out["more"] = True
            break
        try:
            items, deleted, token, full = cloud(cal.icloud_url).changes(cal.icloud_url, cal.sync_token)
        except Exception as e:
            out["errors"].append(f"{cal.name}: {type(e).__name__}")
            continue
        by_path = {_path(r.icloud_href): r for r in synced if r.calendar_id == cal.id and r.icloud_href}

        gone = {_path(h) for h in deleted}
        if full:  # token was lost: anything not listed no longer exists in iCloud
            gone |= set(by_path) - {_path(h) for h, _ in items}
        for p in gone:
            row = by_path.pop(p, None)
            if row is not None:
                by_uid.pop(row.icloud_uid, None)
                session.delete(row)
                out["deleted"] += 1

        to_fetch = [h for h, etag in items
                    if not (_path(h) in by_path and etag and by_path[_path(h)].icloud_etag == etag)]
        complete = True
        for i in range(0, len(to_fetch), batch):
            if i > 0 and clock() >= deadline:  # always make some progress
                complete = False
                break
            try:
                fetched = cloud(cal.icloud_url).fetch(cal.icloud_url, to_fetch[i:i + batch])
            except Exception as e:
                out["errors"].append(f"{cal.name}: {type(e).__name__}")
                complete = False
                break
            fetched_any = True
            for href, etag, data in fetched:
                if _apply_remote(session, user_id, cal, by_path, by_uid, href, etag, data, default_tz):
                    out["changed"] += 1
        session.flush()
        if complete:
            cal.sync_token = token
        else:
            out["more"] = True
            break

    if not out["more"]:
        pending = session.scalars(select(Event).where(Event.user_id == user_id, Event.needs_push.is_(True),
                                                      Event.kind == "event")).all()
        for row in pending:
            if clock() >= deadline:
                out["more"] = True
                break
            cal = session.get(Calendar, row.calendar_id) if row.calendar_id else None
            url = cal.icloud_url if cal else None
            if not (url or row.icloud_href):
                continue
            push_event(session, row, cloud(row.icloud_href or url), url)
            if row not in session or not row.needs_push:
                out["pushed"] += 1
    session.flush()
    return out
