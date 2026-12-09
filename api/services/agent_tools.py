"""Calendar tools for the assistant. Plain code: the facts (what's on, which days are free) are computed
here, and the model only words the answer.

Privacy: everything the model sees goes through `for_model()`: titles and times, never notes or iCloud ids.
Dates are local in the owner's timezone; ranges are inclusive ("from 2026-12-01 to 2026-12-31").
Tools never raise for bad input: they return {"error": "..."} so the model can correct itself.
"""
import uuid
from collections import Counter
from datetime import date, datetime, time, timedelta
from typing import Any, Callable
from zoneinfo import ZoneInfo

from sqlalchemy import select
from sqlalchemy.orm import Session

from api.models import Calendar
from api.services import events as ev
from api.services.owner import user_tz

MAX_ITEMS = 200  # list_events cap
MAX_SEARCH = 5  # per direction (upcoming / past)
MAX_RANGE_DAYS = 366
MAX_SLOT_DAYS = 31
SUMMARY_ITEMS = 40  # summarize lists items only up to this many
WEEKDAYS = ["Mon", "Tue", "Wed", "Thu", "Fri", "Sat", "Sun"]


class ToolError(ValueError):
    pass


# ---------- helpers ----------

def _day(value: Any, field: str) -> date:
    if not isinstance(value, str):
        raise ToolError(f"`{field}` is required, as YYYY-MM-DD")
    try:
        return date.fromisoformat(value)
    except ValueError:
        raise ToolError(f"`{field}` must be a date as YYYY-MM-DD, got {value!r}") from None


def _range(args: dict, max_days: int = MAX_RANGE_DAYS) -> tuple[date, date]:
    d0, d1 = _day(args.get("from"), "from"), _day(args.get("to"), "to")
    if d1 < d0:
        raise ToolError("`from` must be on or before `to`")
    if (d1 - d0).days + 1 > max_days:
        raise ToolError(f"range is longer than {max_days} days; ask for a shorter range")
    return d0, d1


def _hhmm(value: Any, field: str) -> time:
    try:
        return time.fromisoformat(value)
    except (TypeError, ValueError):
        raise ToolError(f"`{field}` must be a time as HH:MM") from None


class Ctx:
    """One owner's calendar, loaded per tool call."""

    def __init__(self, session: Session, user_id: uuid.UUID, today: date | None):
        self.session, self.user_id = session, user_id
        self.tz_name = user_tz(session, user_id)
        self.tz = ZoneInfo(self.tz_name)
        self.today = today or datetime.now(self.tz).date()
        self.calendars = {str(c.id): c.name for c in session.scalars(select(Calendar).where(Calendar.user_id == user_id))}

    def items(self, d0: date, d1: date) -> list[dict]:
        """Raw items for local days d0..d1 inclusive."""
        start, end = d0.isoformat(), (d1 + timedelta(days=1)).isoformat()
        a, b, w0, w1 = ev.window(start, end, self.tz_name)
        return ev.list_items(self.session, self.user_id, a, b, w0, w1, self.tz_name)

    def local(self, iso: str) -> datetime:
        return datetime.fromisoformat(iso.replace("Z", "+00:00")).astimezone(self.tz)

    def days_of(self, item: dict) -> list[date]:
        """Local days an item touches (timed: start through end; all-day: end exclusive; task: due day)."""
        if item["kind"] == "task":
            due = item["due"]
            if not due:
                return []
            return [date.fromisoformat(due) if len(due) == 10 else self.local(due).date()]
        if item["all_day"]:
            d, end = date.fromisoformat(item["start"]), date.fromisoformat(item["end"])
            return [d + timedelta(days=i) for i in range(max((end - d).days, 1))]
        s, e = self.local(item["start"]), self.local(item["end"])
        last = (e - timedelta(microseconds=1)).date() if e > s else s.date()
        return [s.date() + timedelta(days=i) for i in range((last - s.date()).days + 1)]

    def for_model(self, item: dict) -> dict:
        """The only shape the model ever sees."""
        out: dict[str, Any] = {"id": item["id"], "kind": item["kind"], "title": item["title"]}
        if item["kind"] == "task":
            due = item["due"]
            out["due"] = None if not due else due if len(due) == 10 else self.local(due).strftime("%Y-%m-%d %H:%M")
            out["priority"] = item["priority"]
            out["calendar"] = None
            return out
        if item["all_day"]:
            last = date.fromisoformat(item["end"]) - timedelta(days=1)
            out.update(date=item["start"], start=None, end=None, end_date=max(last, date.fromisoformat(item["start"])).isoformat(),
                       all_day=True)
        else:
            s, e = self.local(item["start"]), self.local(item["end"])
            out.update(date=s.date().isoformat(), start=s.strftime("%H:%M"), end=e.strftime("%H:%M"),
                       end_date=e.date().isoformat(), all_day=False)
        out["calendar"] = self.calendars.get(item["calendar_id"] or "")
        out["recurring"] = item["recurring"]
        return out


# ---------- tools ----------

def list_events(ctx: Ctx, args: dict) -> dict:
    d0, d1 = _range(args)
    items = ctx.items(d0, d1)
    return {"items": [ctx.for_model(i) for i in items[:MAX_ITEMS]], "total": len(items),
            "truncated": len(items) > MAX_ITEMS}


def search_events(ctx: Ctx, args: dict) -> dict:
    text = (args.get("text") or "").strip().casefold()
    if not text:
        raise ToolError("`text` is required: a word from the event title")
    year = timedelta(days=365)
    past = [i for i in ctx.items(ctx.today - year, ctx.today - timedelta(days=1)) if text in i["title"].casefold()]
    upcoming = [i for i in ctx.items(ctx.today, ctx.today + year) if text in i["title"].casefold()]
    return {"upcoming": [ctx.for_model(i) for i in upcoming[:MAX_SEARCH]],
            "past": [ctx.for_model(i) for i in reversed(past[-MAX_SEARCH:])],
            "searched": f"{(ctx.today - year).isoformat()} to {(ctx.today + year).isoformat()}"}


def free_days(ctx: Ctx, args: dict) -> dict:
    d0, d1 = _range(args)
    timed_days: set[date] = set()
    all_day: dict[date, list[str]] = {}
    for item in ctx.items(d0, d1):
        if item["kind"] != "event":
            continue
        for d in ctx.days_of(item):
            if item["all_day"]:
                all_day.setdefault(d, []).append(item["title"])
            else:
                timed_days.add(d)
    days = [d0 + timedelta(days=i) for i in range((d1 - d0).days + 1)]
    return {"free": [d.isoformat() for d in days if d not in timed_days and d not in all_day],
            "only_all_day": [{"date": d.isoformat(), "titles": all_day[d]} for d in days
                             if d in all_day and d not in timed_days]}


def free_slots(ctx: Ctx, args: dict) -> dict:
    d0, d1 = _range(args, MAX_SLOT_DAYS)
    minutes = args.get("minutes")
    if not isinstance(minutes, int) or not 5 <= minutes <= 24 * 60:
        raise ToolError("`minutes` must be a whole number from 5 to 1440")
    day_start = _hhmm(args.get("day_start", "08:00"), "day_start")
    day_end = _hhmm(args.get("day_end", "20:00"), "day_end")
    if day_end <= day_start:
        raise ToolError("`day_end` must be after `day_start`")

    busy = [(ctx.local(i["start"]), ctx.local(i["end"])) for i in ctx.items(d0, d1)
            if i["kind"] == "event" and not i["all_day"]]  # all-day events don't block time
    need = timedelta(minutes=minutes)
    slots = []
    for n in range((d1 - d0).days + 1):
        d = d0 + timedelta(days=n)
        cursor, end = datetime.combine(d, day_start, ctx.tz), datetime.combine(d, day_end, ctx.tz)
        for s, e in sorted(b for b in busy if b[0] < end and b[1] > cursor):
            if s - cursor >= need:
                slots.append((d, cursor, s))
            cursor = max(cursor, e)
        if end - cursor >= need:
            slots.append((d, cursor, end))
    return {"slots": [{"date": d.isoformat(), "start": s.strftime("%H:%M"), "end": e.strftime("%H:%M")}
                      for d, s, e in slots]}


def summarize(ctx: Ctx, args: dict) -> dict:
    d0, d1 = _range(args)
    items = ctx.items(d0, d1)
    events = [i for i in items if i["kind"] == "event"]
    per_day: Counter[date] = Counter()
    for i in events:
        for d in ctx.days_of(i):
            if d0 <= d <= d1:
                per_day[d] += 1
    weekday = Counter(WEEKDAYS[ctx.days_of(i)[0].weekday()] for i in events)
    out: dict[str, Any] = {
        "from": d0.isoformat(), "to": d1.isoformat(), "days": (d1 - d0).days + 1,
        "events": len(events), "tasks": len(items) - len(events), "busy_days": len(per_day),
        "by_calendar": dict(Counter(ctx.calendars.get(i["calendar_id"] or "", "(none)") for i in events)),
        "by_weekday": {d: weekday.get(d, 0) for d in WEEKDAYS},
        "busiest_days": [{"date": d.isoformat(), "count": c}
                         for d, c in sorted(per_day.items(), key=lambda kv: (-kv[1], kv[0]))[:5]],
        "top_titles": [{"title": t, "count": c} for t, c in Counter(i["title"] for i in events).most_common(10)],
        "all_day": [{k: m[k] for k in ("title", "date", "end_date")}
                    for m in (ctx.for_model(i) for i in events if i["all_day"])],
    }
    if len(items) <= SUMMARY_ITEMS:
        out["items"] = [ctx.for_model(i) for i in items]
    return out


TOOLS: dict[str, Callable[[Ctx, dict], dict]] = {
    "list_events": list_events,
    "search_events": search_events,
    "free_days": free_days,
    "free_slots": free_slots,
    "summarize": summarize,
}

_RANGE = {
    "from": {"type": "string", "description": "First local day, YYYY-MM-DD"},
    "to": {"type": "string", "description": "Last local day (inclusive), YYYY-MM-DD"},
}

DECLARATIONS = [
    {"name": "list_events",
     "description": "Events and tasks between two local days, inclusive, sorted by time. Repeating events "
                    "appear once per occurrence. At most 366 days.",
     "parameters": {"type": "object", "properties": _RANGE, "required": ["from", "to"]}},
    {"name": "search_events",
     "description": "Find events whose title contains a word, from one year ago to one year ahead. Returns the "
                    "next few upcoming (soonest first) and the most recent past ones.",
     "parameters": {"type": "object", "properties": {"text": {"type": "string", "description": "Word to find"}},
                    "required": ["text"]}},
    {"name": "free_days",
     "description": "Days with no events at all, plus days that only have all-day events (birthdays, holidays). "
                    "Tasks don't count. At most 366 days.",
     "parameters": {"type": "object", "properties": _RANGE, "required": ["from", "to"]}},
    {"name": "free_slots",
     "description": "Free gaps of at least `minutes` between day_start and day_end on each day. All-day events "
                    "don't block time. At most 31 days.",
     "parameters": {"type": "object", "properties": {
         **_RANGE,
         "minutes": {"type": "integer", "description": "Shortest gap wanted, in minutes"},
         "day_start": {"type": "string", "description": "HH:MM, default 08:00"},
         "day_end": {"type": "string", "description": "HH:MM, default 20:00"}},
         "required": ["from", "to", "minutes"]}},
    {"name": "summarize",
     "description": "Counts for a period: events per calendar and weekday, busiest days, most common titles, "
                    "all-day spans; lists the items too when there are 40 or fewer. Use for 'summary of …'.",
     "parameters": {"type": "object", "properties": _RANGE, "required": ["from", "to"]}},
]


def run(session: Session, user_id: uuid.UUID, name: str, args: dict | None, today: date | None = None) -> dict:
    """Run one tool by name. Never raises for bad input."""
    tool = TOOLS.get(name)
    if tool is None:
        return {"error": f"unknown tool {name!r}; available: {', '.join(TOOLS)}"}
    try:
        return tool(Ctx(session, user_id, today), args or {})
    except (ToolError, ev.Invalid) as e:
        return {"error": str(e)}
