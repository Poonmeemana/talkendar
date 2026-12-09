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

from api.models import Calendar, Event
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


# ---------- proposals (never write; the owner confirms in the browser) ----------

DAY_CODES = {"MO": "Mon", "TU": "Tue", "WE": "Wed", "TH": "Thu", "FR": "Fri", "SA": "Sat", "SU": "Sun"}


def _fmt_day(d: date) -> str:
    return f"{d:%a} {d.day} {d:%b}"


def _fmt_timed(s: datetime, e: datetime) -> str:
    if s.date() == e.date():
        return f"{_fmt_day(s.date())}, {s:%H:%M}–{e:%H:%M}"
    return f"{_fmt_day(s.date())}, {s:%H:%M} – {_fmt_day(e.date())}, {e:%H:%M}"


def _fmt_all_day(d0: date, d1_exclusive: date) -> str:
    last = d1_exclusive - timedelta(days=1)
    return f"{_fmt_day(d0)}, all day" if last <= d0 else f"{_fmt_day(d0)} – {_fmt_day(last)}"


def _fmt_repeat(rrule: str) -> str:
    parts = dict(p.split("=", 1) for p in rrule.split(";") if "=" in p)
    unit = {"DAILY": "daily", "WEEKLY": "weekly", "MONTHLY": "monthly", "YEARLY": "yearly"}.get(parts.get("FREQ"), "")
    days = ", ".join(DAY_CODES.get(d[-2:], d) for d in parts.get("BYDAY", "").split(",") if d)
    return f"repeats {unit}" + (f" on {days}" if days else "")


def _z(dt: datetime) -> str:
    return dt.astimezone(ZoneInfo("UTC")).strftime("%Y-%m-%dT%H:%M:%SZ")


def _row_view(ctx: Ctx, row: Event) -> dict:
    """Chip data for the event a card is about (first occurrence for repeats)."""
    return ctx.for_model(ev.to_output(row))


def _own_row(ctx: Ctx, event_id: Any) -> Event:
    try:
        row = ctx.session.get(Event, uuid.UUID(str(event_id)))
    except ValueError:
        row = None
    if row is None or row.user_id != ctx.user_id or row.deleted_at is not None:
        raise ToolError("no event with that id; find it with list_events or search_events first")
    return row


def _calendar_id(ctx: Ctx, name: Any) -> str | None:
    rows = ctx.session.scalars(select(Calendar).where(Calendar.user_id == ctx.user_id)).all()
    if name:
        match = next((c for c in rows if c.name.casefold() == str(name).strip().casefold()), None)
        if match is None:
            raise ToolError(f"no calendar named {name!r}; calendars: {', '.join(c.name for c in rows)}")
        return str(match.id)
    default = next((c for c in rows if c.is_default), rows[0] if rows else None)
    return str(default.id) if default else None


def _validate(ctx: Ctx, body: dict) -> None:
    """Same checks the events API runs, so a confirmed proposal is accepted."""
    try:
        ev.to_columns(body, ctx.tz_name)
    except ev.Invalid as e:
        msg = str(e)
        raise ToolError(f"`repeat` must be a valid RRULE like FREQ=WEEKLY;BYDAY=MO ({msg})" if "rrule" in msg.lower()
                        or "rule" in msg.lower() else msg) from None


def propose_create(ctx: Ctx, args: dict) -> dict:
    kind = args.get("kind") or "event"
    title = str(args.get("title") or "").strip()
    if not title:
        raise ToolError("`title` is required")
    if kind == "task":
        due = args.get("due")
        if due is not None:
            _day(due, "due")
        body = {"kind": "task", "title": title, "all_day": False, "start": None, "end": None, "rrule": None,
                "due": due, "priority": args.get("priority"), "calendar_id": None}
        _validate(ctx, body)
        summary = f"Add task “{title}”" + (f", due {_fmt_day(date.fromisoformat(due))}" if due else "")
        if body["priority"]:
            summary += f", {body['priority']} priority"
        return {"proposal": {"action": "create", "event_id": None, "body": body, "summary": summary, "undo": None}}
    if kind != "event":
        raise ToolError("`kind` must be event or task")

    d0 = _day(args.get("date"), "date")
    repeat = args.get("repeat") or None
    cal_id = _calendar_id(ctx, args.get("calendar"))
    if args.get("all_day"):
        last = _day(args["end_date"], "end_date") if args.get("end_date") else d0
        if last < d0:
            raise ToolError("`end_date` must be on or after `date`")
        body = {"kind": "event", "title": title, "all_day": True, "start": d0.isoformat(),
                "end": (last + timedelta(days=1)).isoformat(), "rrule": repeat, "due": None, "priority": None,
                "calendar_id": cal_id}
        when = _fmt_all_day(d0, last + timedelta(days=1))
    else:
        if not args.get("start"):
            raise ToolError("`start` is required as HH:MM for a timed event (or set all_day to true)")
        s = datetime.combine(d0, _hhmm(args["start"], "start"), ctx.tz)
        if args.get("end"):
            end_day = _day(args["end_date"], "end_date") if args.get("end_date") else d0
            e = datetime.combine(end_day, _hhmm(args["end"], "end"), ctx.tz)
            if e <= s:
                raise ToolError("`end` must be after `start`")
        else:
            e = s + timedelta(hours=1)
        body = {"kind": "event", "title": title, "all_day": False, "start": _z(s), "end": _z(e), "rrule": repeat,
                "due": None, "priority": None, "calendar_id": cal_id}
        when = _fmt_timed(s, e)
    _validate(ctx, body)
    summary = f"Add “{title}”, {when}"
    if repeat:
        summary += f", {_fmt_repeat(repeat)}"
    if cal_id:
        summary += f", in {ctx.calendars.get(cal_id, '')}"
    return {"proposal": {"action": "create", "event_id": None, "body": body, "summary": summary, "undo": None}}


def propose_update(ctx: Ctx, args: dict) -> dict:
    row = _own_row(ctx, args.get("event_id"))
    if row.edit_blocked:
        raise ToolError(f"“{row.title}” {row.edit_blocked}")
    body: dict[str, Any] = {}
    said: list[str] = []
    new_title = str(args.get("title") or "").strip()
    if new_title and new_title != row.title:
        body["title"] = new_title
        said.append(f"Rename “{row.title}” to “{new_title}”")
    wants_time = any(args.get(k) for k in ("date", "start", "end", "end_date", "due"))

    if wants_time and row.kind == "task":
        due = _day(args.get("due") or args.get("date"), "due")
        if row.due_date != due:
            body["due"] = due.isoformat()
            said.append(f"Change “{row.title}” due date to {_fmt_day(due)}")
    elif wants_time:
        if row.rrule:
            raise ToolError(f"“{row.title}” is a repeating event; its time can only be changed on the iPhone for now. "
                            "Renaming is fine.")
        if row.all_day:
            d0 = _day(args["date"], "date") if args.get("date") else row.start_date
            length = row.end_date - row.start_date
            d1 = (_day(args["end_date"], "end_date") + timedelta(days=1)) if args.get("end_date") else d0 + length
            if d1 <= d0:
                raise ToolError("`end_date` must be on or after `date`")
            if (d0, d1) != (row.start_date, row.end_date):
                body.update(all_day=True, start=d0.isoformat(), end=d1.isoformat())
                said.append(f"Move “{row.title}” from {_fmt_all_day(row.start_date, row.end_date)} to "
                            f"{_fmt_all_day(d0, d1)}")
        else:
            old_s, old_e = ev.utc(row.start_at).astimezone(ctx.tz), ev.utc(row.end_at).astimezone(ctx.tz)
            day = _day(args["date"], "date") if args.get("date") else old_s.date()
            s = datetime.combine(day, _hhmm(args["start"], "start") if args.get("start") else old_s.time(), ctx.tz)
            if args.get("end"):
                end_day = _day(args["end_date"], "end_date") if args.get("end_date") else day
                e = datetime.combine(end_day, _hhmm(args["end"], "end"), ctx.tz)
                if e <= s:
                    raise ToolError("`end` must be after `start`")
            else:
                e = s + (old_e - old_s)
            if (s, e) != (old_s, old_e):
                body.update(all_day=False, start=_z(s), end=_z(e))
                said.append(f"Move “{row.title}” from {_fmt_timed(old_s, old_e)} to {_fmt_timed(s, e)}")
    if not body:
        raise ToolError("nothing to change: give a new title, date or time that differs from the current one")
    _validate(ctx, {**ev.to_input(row), **body})
    summary = said[0] if len(said) == 1 else f"{said[0]}, and move it to {said[1].split(' to ')[-1]}"
    old = ev.to_output(row)
    undo = {k: old[k] for k in body}  # PATCH back to the current values
    return {"proposal": {"action": "update", "event_id": str(row.id), "body": body, "summary": summary,
                         "undo": undo, "event": _row_view(ctx, row)}}


def propose_delete(ctx: Ctx, args: dict) -> dict:
    row = _own_row(ctx, args.get("event_id"))
    if row.kind == "task":
        when = f"due {_fmt_day(row.due_date)}" if row.due_date else "no due date"
    elif row.all_day:
        when = _fmt_all_day(row.start_date, row.end_date)
    else:
        when = _fmt_timed(ev.utc(row.start_at).astimezone(ctx.tz), ev.utc(row.end_at).astimezone(ctx.tz))
    what = f"every repeat of “{row.title}”" if row.rrule else f"“{row.title}”"
    old = ev.to_output(row)
    undo = {k: old[k] for k in ("kind", "title", "notes", "all_day", "start", "end", "rrule", "due", "priority",
                                "calendar_id", "timezone")}  # POST to recreate (browser only; never sent to the model)
    return {"proposal": {"action": "delete", "event_id": str(row.id), "body": None,
                         "summary": f"Delete {what}, {when}" + (f", {_fmt_repeat(row.rrule)}" if row.rrule else ""),
                         "undo": undo, "event": _row_view(ctx, row)}}


TOOLS: dict[str, Callable[[Ctx, dict], dict]] = {
    "list_events": list_events,
    "search_events": search_events,
    "free_days": free_days,
    "free_slots": free_slots,
    "summarize": summarize,
    "propose_create": propose_create,
    "propose_update": propose_update,
    "propose_delete": propose_delete,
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
    {"name": "propose_create",
     "description": "Prepare a new event or task for the owner to confirm. Saves nothing. Timed events need date "
                    "and start; end defaults to one hour later. Calendar defaults to the owner's default.",
     "parameters": {"type": "object", "properties": {
         "kind": {"type": "string", "enum": ["event", "task"]},
         "title": {"type": "string"},
         "date": {"type": "string", "description": "Local start day, YYYY-MM-DD (events)"},
         "start": {"type": "string", "description": "HH:MM, 24-hour (timed events)"},
         "end": {"type": "string", "description": "HH:MM, 24-hour (optional)"},
         "end_date": {"type": "string", "description": "Last day, YYYY-MM-DD, for multi-day events (optional)"},
         "all_day": {"type": "boolean"},
         "calendar": {"type": "string", "description": "Calendar name (optional)"},
         "repeat": {"type": "string", "description": "RRULE such as FREQ=WEEKLY;BYDAY=MO,WE (optional)"},
         "due": {"type": "string", "description": "Task due day, YYYY-MM-DD (tasks)"},
         "priority": {"type": "string", "enum": ["high", "medium", "low"]}},
         "required": ["title"]}},
    {"name": "propose_update",
     "description": "Prepare a change to one event or task (rename, move to another day or time, new due date) for "
                    "the owner to confirm. Saves nothing. Moving keeps the length unless end is given. Repeating "
                    "events can only be renamed. Get event_id from list_events or search_events.",
     "parameters": {"type": "object", "properties": {
         "event_id": {"type": "string"}, "title": {"type": "string"},
         "date": {"type": "string", "description": "New local day, YYYY-MM-DD"},
         "start": {"type": "string", "description": "New start, HH:MM"}, "end": {"type": "string", "description": "HH:MM"},
         "end_date": {"type": "string", "description": "YYYY-MM-DD"},
         "due": {"type": "string", "description": "New task due day, YYYY-MM-DD"}},
         "required": ["event_id"]}},
    {"name": "propose_delete",
     "description": "Prepare deleting one event or task (all repeats for a repeating event) for the owner to "
                    "confirm. Saves nothing. Get event_id from list_events or search_events.",
     "parameters": {"type": "object", "properties": {"event_id": {"type": "string"}}, "required": ["event_id"]}},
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
