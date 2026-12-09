"""iCloud CalDAV: event row -> iCalendar, push on save, calendar discovery.

`cloud` objects have put(url, ics, etag) -> (status, etag), delete(url, etag) -> status and
discover() -> ([(name, url)], [problem]). ICloud below is the real one; tests pass a fake.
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
    for name, url in calendars:
        cal = existing.get(url)
        if cal is None:
            cal = Calendar(user_id=user_id, name=name, icloud_url=url)
            session.add(cal)
        cal.name = name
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
                        out.append((cal.get_display_name(), str(cal.url)))
                    break
                except Exception as e:
                    if attempt == 2:
                        problems.append(f"{str(cal.url).rstrip('/').rsplit('/', 1)[-1]}: {type(e).__name__}")
        return out, problems

    def _etag(self, url: str) -> str | None:
        body = '<?xml version="1.0"?><d:propfind xmlns:d="DAV:"><d:prop><d:getetag/></d:prop></d:propfind>'
        r = self.client.request(url, "PROPFIND", body, {"Depth": "0", "Content-Type": "application/xml"})
        m = re.search(r"<[^>]*getetag[^>]*>([^<]+)<", r.raw if isinstance(r.raw, str) else r.raw.decode())
        return m.group(1) if m else None
