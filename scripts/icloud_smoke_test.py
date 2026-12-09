"""iCloud CalDAV smoke test: list calendars, then create -> read -> delete one test event.

Usage: .venv/Scripts/python scripts/icloud_smoke_test.py
Needs ICLOUD_USERNAME and ICLOUD_APP_PASSWORD in .env. Never prints the password.
"""
import os
import sys
import time
import uuid
from datetime import datetime, timedelta, timezone

from caldav import DAVClient
from caldav.lib.error import NotFoundError
from dotenv import load_dotenv
from icalendar import Calendar as ICal
from icalendar import Event as IEvent

ICLOUD_URL = "https://caldav.icloud.com"
TITLE = "Talkendar smoke test"


def step(name: str, t0: float) -> float:
    now = time.perf_counter()
    print(f"  ok  {name} ({now - t0:.2f}s)")
    return now


def build_event(uid: str, start: datetime) -> str:
    cal = ICal()
    cal.add("prodid", "-//Talkendar//smoke test//EN")
    cal.add("version", "2.0")
    ev = IEvent()
    ev.add("uid", uid)
    ev.add("summary", TITLE)
    ev.add("dtstamp", datetime.now(timezone.utc))
    ev.add("dtstart", start)
    ev.add("dtend", start + timedelta(minutes=30))
    cal.add_component(ev)
    return cal.to_ical().decode()


def main() -> int:
    sys.stdout.reconfigure(encoding="utf-8")  # calendar names can be non-ASCII (e.g. Thai)
    load_dotenv()
    user = os.environ.get("ICLOUD_USERNAME", "").strip().strip('"')
    password = os.environ.get("ICLOUD_APP_PASSWORD", "").strip().strip('"')
    if not user or not password:
        print("ICLOUD_USERNAME / ICLOUD_APP_PASSWORD missing in .env")
        return 1

    try:
        return run(user, password)
    except Exception as e:  # never let the password leak through an error message
        print("FAILED:", type(e).__name__, str(e).replace(password, "<password>")[:300])
        return 1


def run(user: str, password: str) -> int:
    t = time.perf_counter()
    client = DAVClient(url=ICLOUD_URL, username=user, password=password, timeout=15)
    principal = client.get_principal()
    t = step("signed in", t)

    calendars = principal.get_calendars()
    t = step(f"found {len(calendars)} calendars", t)
    event_cals, todo_cals = [], []
    for cal in calendars:
        try:
            comps = cal.get_supported_components()
        except Exception:
            comps = []
        name = cal.get_display_name()
        print(f"      - {name!r}: {', '.join(comps) or 'unknown'}")
        if "VEVENT" in comps:
            event_cals.append(cal)
        if "VTODO" in comps:
            todo_cals.append(cal)

    if not event_cals:
        print("No calendar accepts events (VEVENT).")
        return 1
    wanted = os.environ.get("ICLOUD_TEST_CALENDAR")
    target = next((c for c in event_cals if c.get_display_name() == wanted), event_cals[0])
    print(f"  using calendar {target.get_display_name()!r}")

    uid = f"talkendar-smoke-{uuid.uuid4()}"
    start = (datetime.now(timezone.utc) + timedelta(days=1)).replace(minute=0, second=0, microsecond=0)
    created = None
    try:
        created = target.add_event(build_event(uid, start))
        t = step("created test event", t)

        found = target.get_event_by_uid(uid)
        comp = found.icalendar_component
        assert str(comp["summary"]) == TITLE, comp["summary"]
        assert comp["dtstart"].dt == start, comp["dtstart"].dt
        etag = getattr(found, "props", {}) or {}
        t = step(f"read it back (summary + start match){' with etag' if etag else ''}", t)

        try:
            objs = target.get_objects_by_sync_token(load_objects=False)
            print(f"  ok  sync-token supported ({len(list(objs))} objects in calendar)")
        except Exception as e:
            print(f"  --  sync-token not available: {type(e).__name__}")
    finally:
        if created is not None:
            created.delete()
            t = step("deleted test event", t)

    try:
        target.get_event_by_uid(uid)
        print("  !!  test event still there after delete")
        return 1
    except NotFoundError:
        step("confirmed it is gone", t)

    print(f"\nReminders over CalDAV: {len(todo_cals)} task list(s) accept VTODO"
          + (f": {', '.join(repr(c.get_display_name()) for c in todo_cals)}" if todo_cals else ""))
    print("OK")
    return 0


if __name__ == "__main__":
    sys.exit(main())
