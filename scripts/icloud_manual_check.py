"""Manual two-way check with a real iPhone, in three runs:

  create  - add "Talkendar test" tomorrow 10:00-11:00 (Asia/Bangkok) and save a sync-token baseline
  sync    - fetch changes since the baseline in every event calendar (pick up an event added on the iPhone)
  delete  - delete the test event and the events *created* after the baseline (edited ones are left alone)

Usage: .venv/Scripts/python scripts/icloud_manual_check.py create|sync|delete
State (event URLs, sync tokens; no secrets) is kept in scripts/.icloud_check_state.json (git-ignored).
"""
import json
import os
import sys
import uuid
from datetime import datetime, timedelta, timezone
from pathlib import Path
from zoneinfo import ZoneInfo

from caldav import DAVClient
from dotenv import load_dotenv
from icalendar import Calendar as ICal
from icalendar import Event as IEvent

STATE = Path(__file__).with_name(".icloud_check_state.json")
TZ = ZoneInfo("Asia/Bangkok")
TARGET = "ที่ทำงาน"
TITLE = "Talkendar test"


def client(base: str = "https://caldav.icloud.com") -> tuple[DAVClient, str]:
    """`base` must be the host the calendars live on (e.g. https://p51-caldav.icloud.com) to open saved URLs."""
    load_dotenv()
    user = os.environ["ICLOUD_USERNAME"].strip().strip('"')
    password = os.environ["ICLOUD_APP_PASSWORD"].strip().strip('"')
    return DAVClient(url=base, username=user, password=password, timeout=15), password


def local(dt) -> str:
    if isinstance(dt, datetime):
        return dt.astimezone(TZ).strftime("%a %d %b %H:%M")
    return dt.strftime("%a %d %b (all day)")


def event_calendars(c: DAVClient):
    cals = []
    for cal in c.get_principal().get_calendars():
        try:
            if "VEVENT" in cal.get_supported_components():
                cals.append(cal)
        except Exception:
            pass
    return cals


def create(c: DAVClient) -> None:
    cals = event_calendars(c)
    target = next(cal for cal in cals if cal.get_display_name() == TARGET)
    tomorrow = (datetime.now(TZ) + timedelta(days=1)).date()
    start = datetime(tomorrow.year, tomorrow.month, tomorrow.day, 10, tzinfo=TZ).astimezone(timezone.utc)

    ical = ICal()
    ical.add("prodid", "-//Talkendar//manual check//EN")
    ical.add("version", "2.0")
    ev = IEvent()
    uid = f"talkendar-test-{uuid.uuid4()}"
    for k, v in [("uid", uid), ("summary", TITLE), ("dtstamp", datetime.now(timezone.utc)),
                 ("dtstart", start), ("dtend", start + timedelta(hours=1))]:
        ev.add(k, v)
    ical.add_component(ev)
    obj = target.add_event(ical.to_ical().decode())
    print(f"Created {TITLE!r} in {TARGET!r}: {local(start)}-{local(start + timedelta(hours=1))[-5:]}")

    # Baseline sync token per event calendar, taken AFTER our own event exists.
    baseline = datetime.now(timezone.utc)
    tokens = {}
    for cal in cals:
        tokens[str(cal.url)] = {"name": cal.get_display_name(),
                                "token": cal.get_objects_by_sync_token(load_objects=False).sync_token}
    STATE.write_text(json.dumps({"created": {"uid": uid, "url": str(obj.url), "calendar": str(target.url)},
                                 "baseline": baseline.isoformat(), "tokens": tokens, "new_events": []},
                                indent=2, ensure_ascii=False), encoding="utf-8")
    print(f"Saved sync-token baseline for {len(tokens)} calendars: {', '.join(t['name'] for t in tokens.values())}")


def sync(c: DAVClient) -> None:
    state = json.loads(STATE.read_text(encoding="utf-8"))
    baseline = datetime.fromisoformat(state["baseline"])
    known = {e["url"] for e in state["new_events"]}
    total = 0
    for url, info in state["tokens"].items():
        cal = c.calendar(url=url)
        res = cal.get_objects_by_sync_token(sync_token=info["token"], load_objects=True, disable_fallback=True)
        changes = list(res.objects)
        print(f"{info['name']!r}: {len(changes)} changed, {len(res.deleted_urls)} deleted since baseline")
        for obj in changes:
            comp = obj.icalendar_component
            created = comp.get("created")
            is_new = created is not None and created.dt >= baseline
            print(f"   {'NEW ' if is_new else 'EDIT'}  {str(comp.get('summary'))!r}  {local(comp['dtstart'].dt)}"
                  f"  (uid {str(comp['uid'])[:12]}...)")
            if is_new and str(obj.url) not in known:
                state["new_events"].append({"url": str(obj.url), "calendar": url, "summary": str(comp.get("summary"))})
                known.add(str(obj.url))
            total += 1
        info["token"] = res.sync_token  # next run shows only newer changes
    STATE.write_text(json.dumps(state, indent=2, ensure_ascii=False), encoding="utf-8")
    if not total:
        print("No changes yet. (Add the event on the iPhone, wait a few seconds, run sync again.)")
    if state["new_events"]:
        print("Will be deleted by `delete`:", ", ".join(repr(e["summary"]) for e in state["new_events"]),
              f"+ {TITLE!r}")


def delete(c: DAVClient) -> None:
    state = json.loads(STATE.read_text(encoding="utf-8"))
    targets = [(TITLE, state["created"]["calendar"], state["created"]["url"])]
    targets += [(e["summary"], e["calendar"], e["url"]) for e in state["new_events"]]
    for summary, cal_url, url in targets:
        try:
            c.calendar(url=cal_url).event_by_url(url).delete()
            print(f"Deleted {summary!r}")
        except Exception as e:
            print(f"Could not delete {summary!r}: {type(e).__name__}")
    STATE.unlink()
    print("State file removed.")


def main() -> int:
    sys.stdout.reconfigure(encoding="utf-8")
    cmd = sys.argv[1] if len(sys.argv) > 1 else ""
    if cmd not in {"create", "sync", "delete"}:
        print(__doc__)
        return 1
    base = "https://caldav.icloud.com"
    if cmd != "create" and STATE.exists():
        # Saved calendar URLs live on the account's own iCloud host; connect there directly.
        from urllib.parse import urlsplit
        u = urlsplit(json.loads(STATE.read_text(encoding="utf-8"))["created"]["calendar"])
        base = f"{u.scheme}://{u.netloc}"
    c, password = client(base)
    try:
        {"create": create, "sync": sync, "delete": delete}[cmd](c)
        return 0
    except Exception as e:
        print("FAILED:", type(e).__name__, str(e).replace(password, "<password>")[:300])
        return 1


if __name__ == "__main__":
    sys.exit(main())
