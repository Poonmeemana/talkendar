"""/api/events: list a range (recurring rows expanded), create, update, soft-delete. Always scoped to the user."""
import uuid
from datetime import datetime, timezone
from typing import Any, Literal
from zoneinfo import ZoneInfo

from fastapi import APIRouter, Depends, HTTPException, Query, Response
from pydantic import BaseModel
from sqlalchemy import and_, or_, select
from sqlalchemy.orm import Session

from api.deps import current_user_id, get_session
from api.models import Event, User
from api.services import events as ev

router = APIRouter(prefix="/api/events", tags=["events"])


class EventIn(BaseModel):
    kind: Literal["event", "task"] = "event"
    title: str
    notes: str | None = None
    all_day: bool = False
    start: str | None = None
    end: str | None = None
    rrule: str | None = None
    due: str | None = None
    priority: str | None = None
    calendar_id: uuid.UUID | None = None
    timezone: str | None = None


class EventPatch(BaseModel):
    kind: Literal["event", "task"] | None = None
    title: str | None = None
    notes: str | None = None
    all_day: bool | None = None
    start: str | None = None
    end: str | None = None
    rrule: str | None = None
    due: str | None = None
    priority: str | None = None
    calendar_id: uuid.UUID | None = None
    timezone: str | None = None


def user_tz(session: Session, user_id: uuid.UUID) -> str:
    user = session.get(User, user_id)
    return user.timezone if user else "Asia/Bangkok"


def columns_or_422(data: dict[str, Any], tz: str) -> dict[str, Any]:
    try:
        return ev.to_columns(data, tz)
    except ev.Invalid as e:
        raise HTTPException(422, str(e)) from None


def own_row(session: Session, user_id: uuid.UUID, event_id: str) -> Event:
    try:
        eid = uuid.UUID(event_id)
    except ValueError:
        raise HTTPException(404, "Not found") from None
    row = session.scalar(select(Event).where(Event.id == eid, Event.user_id == user_id, Event.deleted_at.is_(None)))
    if row is None:
        raise HTTPException(404, "Not found")
    return row


@router.get("")
def list_events(start: str = Query(alias="from"), end: str = Query(alias="to"),
                session: Session = Depends(get_session), user_id: uuid.UUID = Depends(current_user_id)):
    tz = user_tz(session, user_id)
    try:
        d0, d1, w0, w1 = ev.window(start, end, tz)
    except ev.Invalid as e:
        raise HTTPException(422, str(e)) from None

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
    items = [item for row in rows for item in ev.occurrences(row, d0, d1, w0, w1)]
    zone = ZoneInfo(tz)
    items.sort(key=lambda i: ev.sort_key(i, zone))
    return {"items": items}


@router.post("", status_code=201)
def create_event(body: EventIn, session: Session = Depends(get_session),
                 user_id: uuid.UUID = Depends(current_user_id)):
    cols = columns_or_422(body.model_dump(), user_tz(session, user_id))
    row = Event(user_id=user_id, **cols)
    session.add(row)
    session.commit()
    return ev.to_output(row)


@router.patch("/{event_id}")
def update_event(event_id: str, body: EventPatch, session: Session = Depends(get_session),
                 user_id: uuid.UUID = Depends(current_user_id)):
    row = own_row(session, user_id, event_id)
    data = {**ev.to_input(row), **body.model_dump(exclude_unset=True)}
    for key, value in columns_or_422(data, user_tz(session, user_id)).items():
        setattr(row, key, value)
    session.commit()
    return ev.to_output(row)


@router.delete("/{event_id}", status_code=204)
def delete_event(event_id: str, session: Session = Depends(get_session),
                 user_id: uuid.UUID = Depends(current_user_id)):
    row = own_row(session, user_id, event_id)
    row.deleted_at = datetime.now(timezone.utc)  # kept until the delete is pushed to iCloud
    session.commit()
    return Response(status_code=204)
