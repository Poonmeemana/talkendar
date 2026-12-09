"""Event/task validation (API input -> DB columns) and RRULE expansion for a visible range.

API shape: timed values are ISO-8601 UTC strings ("2026-12-23T07:00:00Z"); all-day values and
date-only dues are local dates ("2026-12-23", all-day end exclusive). Same shape as lib/parser.ts.
"""
import re
from datetime import date, datetime, time, timedelta, timezone
from typing import Any
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from dateutil.rrule import rrulestr

from api.models import Event

UTC = timezone.utc
DATE_RE = re.compile(r"^\d{4}-\d{2}-\d{2}$")
RRULE_RE = re.compile(r"^[A-Z0-9=;,:+\-]+$")
MAX_TITLE = 500
MAX_RANGE_DAYS = 400


class Invalid(ValueError):
    pass


# ---------- parsing helpers ----------

def _date(value: Any, field: str) -> date:
    if not isinstance(value, str) or not DATE_RE.match(value):
        raise Invalid(f"{field} must be a date like 2026-12-23")
    try:
        return date.fromisoformat(value)
    except ValueError as e:
        raise Invalid(f"{field}: {e}") from None


def _instant(value: Any, field: str) -> datetime:
    if not isinstance(value, str) or DATE_RE.match(value):
        raise Invalid(f"{field} must be a date-time with a timezone, like 2026-12-23T07:00:00Z")
    try:
        dt = datetime.fromisoformat(value)
    except ValueError as e:
        raise Invalid(f"{field}: {e}") from None
    if dt.tzinfo is None:
        raise Invalid(f"{field} needs a timezone (Z or +07:00)")
    return dt.astimezone(UTC)


def _zone(name: str) -> ZoneInfo:
    try:
        return ZoneInfo(name)
    except (ZoneInfoNotFoundError, ValueError):
        raise Invalid(f"unknown timezone {name!r}") from None


def utc(dt: datetime | None) -> datetime | None:
    """SQLite returns naive datetimes; everything stored is UTC."""
    if dt is None:
        return None
    return dt.replace(tzinfo=UTC) if dt.tzinfo is None else dt.astimezone(UTC)


def iso(dt: datetime | None) -> str | None:
    return utc(dt).strftime("%Y-%m-%dT%H:%M:%SZ") if dt else None


def _rule(rrule: str, dtstart: datetime):
    if not RRULE_RE.match(rrule) or "FREQ=" not in rrule:
        raise Invalid("rrule must be a single RRULE value like FREQ=WEEKLY;BYDAY=MO,WE")
    try:
        return rrulestr(rrule, dtstart=dtstart)
    except (ValueError, TypeError) as e:
        raise Invalid(f"rrule: {e}") from None


# ---------- input -> columns ----------

def to_columns(data: dict[str, Any], default_tz: str) -> dict[str, Any]:
    """Validate API input and return the Event column values. Raises Invalid."""
    kind = data.get("kind", "event")
    title = (data.get("title") or "").strip()
    if not title:
        raise Invalid("title is required")
    if len(title) > MAX_TITLE:
        raise Invalid(f"title is longer than {MAX_TITLE} characters")
    tz_name = data.get("timezone") or default_tz
    tz = _zone(tz_name)

    cols: dict[str, Any] = {
        "kind": kind, "title": title, "notes": data.get("notes"), "timezone": tz_name,
        "calendar_id": data.get("calendar_id"), "all_day": False, "rrule": None,
        "start_at": None, "end_at": None, "start_date": None, "end_date": None,
        "due_at": None, "due_date": None, "priority": None,
    }
    start, end, rrule, due = data.get("start"), data.get("end"), data.get("rrule"), data.get("due")

    if kind == "task":
        if start is not None or end is not None or rrule:
            raise Invalid("tasks have no start, end or rrule; use due")
        if data.get("priority") not in (None, "high", "medium", "low"):
            raise Invalid("priority must be high, medium or low")
        cols["priority"] = data.get("priority")
        if due is not None:
            if isinstance(due, str) and DATE_RE.match(due):
                cols["due_date"] = _date(due, "due")
            else:
                cols["due_at"] = _instant(due, "due")
        return cols

    if kind != "event":
        raise Invalid("kind must be event or task")
    if due is not None or data.get("priority") is not None:
        raise Invalid("events have no due date or priority")
    if start is None or end is None:
        raise Invalid("events need start and end")

    if data.get("all_day"):
        s, e = _date(start, "start"), _date(end, "end")
        if e <= s:
            raise Invalid("end must be after start (all-day end is exclusive)")
        cols.update(all_day=True, start_date=s, end_date=e)
        dtstart = datetime.combine(s, time())
    else:
        s, e = _instant(start, "start"), _instant(end, "end")
        if e <= s:
            raise Invalid("end must be after start")
        cols.update(start_at=s, end_at=e)
        dtstart = s.astimezone(tz)

    if rrule:
        _rule(rrule, dtstart)  # validate now so listing never fails on a stored rule
        cols["rrule"] = rrule
    return cols


def to_input(row: Event) -> dict[str, Any]:
    """Current row in API input shape (used to apply a PATCH and re-validate)."""
    out = to_output(row)
    data = {k: out[k] for k in ("kind", "title", "notes", "all_day", "start", "end", "rrule", "due",
                                "priority", "timezone")}
    data["calendar_id"] = row.calendar_id  # keep the UUID (to_output gives a string)
    return data


def to_output(row: Event) -> dict[str, Any]:
    if row.all_day:
        start, end = row.start_date.isoformat(), row.end_date.isoformat()
    else:
        start, end = iso(row.start_at), iso(row.end_at)
    return {
        "id": str(row.id), "kind": row.kind, "title": row.title, "notes": row.notes,
        "all_day": row.all_day, "start": start, "end": end, "timezone": row.timezone, "rrule": row.rrule,
        "recurring": bool(row.rrule),
        "due": row.due_date.isoformat() if row.due_date else iso(row.due_at),
        "priority": row.priority, "calendar_id": str(row.calendar_id) if row.calendar_id else None,
        "completed_at": iso(row.completed_at),
        "synced": not row.needs_push, "sync_error": row.push_error, "edit_blocked": row.edit_blocked,
    }


# ---------- range ----------

def window(from_s: str, to_s: str, tz_name: str) -> tuple[date, date, datetime, datetime]:
    """Local-date range [from, to) -> (from_date, to_date, start_utc, end_utc)."""
    d0, d1 = _date(from_s, "from"), _date(to_s, "to")
    if d1 <= d0:
        raise Invalid("to must be after from")
    if (d1 - d0).days > MAX_RANGE_DAYS:
        raise Invalid(f"range is longer than {MAX_RANGE_DAYS} days")
    tz = _zone(tz_name)
    return d0, d1, datetime.combine(d0, time(), tz).astimezone(UTC), datetime.combine(d1, time(), tz).astimezone(UTC)


def occurrences(row: Event, d0: date, d1: date, w0: datetime, w1: datetime) -> list[dict[str, Any]]:
    """The row's occurrences overlapping the window (one item for non-recurring rows)."""
    base = to_output(row)
    if not row.rrule:
        return [base]
    items = []
    if row.all_day:
        length = row.end_date - row.start_date
        rule = _rule(row.rrule, datetime.combine(row.start_date, time()))
        for occ in rule.between(datetime.combine(d0, time()) - length, datetime.combine(d1, time()), inc=False):
            items.append({**base, "start": occ.date().isoformat(), "end": (occ.date() + length).isoformat()})
    else:
        tz = ZoneInfo(row.timezone)
        start, length = utc(row.start_at), utc(row.end_at) - utc(row.start_at)
        rule = _rule(row.rrule, start.astimezone(tz))
        for occ in rule.between((w0 - length).astimezone(tz), w1.astimezone(tz), inc=False):
            items.append({**base, "start": iso(occ), "end": iso(occ + length)})
    return items


def sort_key(item: dict[str, Any], tz: ZoneInfo) -> tuple:
    value = item["start"] or item["due"]
    if DATE_RE.match(value):
        return (value, 0, value, item["title"])
    local = datetime.fromisoformat(value).astimezone(tz)
    return (local.date().isoformat(), 1, value, item["title"])


def list_items(session, user_id, d0: date, d1: date, w0: datetime, w1: datetime, tz_name: str) -> list[dict[str, Any]]:
    """Every event occurrence and task in the window, sorted. Shared by the API and the assistant tools."""
    from sqlalchemy import and_, or_, select

    in_range = or_(
        # one-off timed / all-day events overlapping the window
        and_(Event.kind == "event", Event.rrule.is_(None), Event.all_day.is_(False),
             Event.start_at < w1, Event.end_at > w0),
        and_(Event.kind == "event", Event.rrule.is_(None), Event.all_day.is_(True),
             Event.start_date < d1, Event.end_date > d0),
        # recurring series that started before the window ends (expanded below)
        and_(Event.kind == "event", Event.rrule.is_not(None),
             or_(Event.start_at < w1, Event.start_date < d1)),
        # tasks by due date
        and_(Event.kind == "task", or_(and_(Event.due_date >= d0, Event.due_date < d1),
                                       and_(Event.due_at >= w0, Event.due_at < w1))),
    )
    rows = session.scalars(select(Event).where(Event.user_id == user_id, Event.deleted_at.is_(None), in_range))
    items = [item for row in rows for item in occurrences(row, d0, d1, w0, w1)]
    zone = ZoneInfo(tz_name)
    items.sort(key=lambda i: sort_key(i, zone))
    return items
