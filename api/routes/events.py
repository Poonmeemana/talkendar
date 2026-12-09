"""/api/events: list a range (recurring rows expanded), create, update, soft-delete. Always scoped to the user."""
import uuid
from datetime import datetime, timezone
from typing import Any, Literal

from fastapi import APIRouter, Depends, HTTPException, Query, Request, Response
from pydantic import BaseModel
from sqlalchemy import select
from sqlalchemy.orm import Session

from api.deps import cloud_for, current_user_id, get_session
from api.models import Calendar, Event
from api.services import caldav_sync as sync
from api.services import events as ev
from api.services.owner import user_tz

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


def columns_or_422(data: dict[str, Any], tz: str) -> dict[str, Any]:
    try:
        return ev.to_columns(data, tz)
    except ev.Invalid as e:
        raise HTTPException(422, str(e)) from None


def resolve_calendar(session: Session, user_id: uuid.UUID, cols: dict[str, Any]) -> None:
    """Events go to the chosen calendar (must be the user's) or the default one; tasks to none."""
    if cols["kind"] != "event":
        cols["calendar_id"] = None
        return
    if cols["calendar_id"] is not None:
        if session.scalar(select(Calendar.id).where(Calendar.id == cols["calendar_id"], Calendar.user_id == user_id)) is None:
            raise HTTPException(422, "unknown calendar")
        return
    cols["calendar_id"] = session.scalar(select(Calendar.id).where(Calendar.user_id == user_id, Calendar.is_default))


def push(request: Request, session: Session, row: Event) -> None:
    """Push one change to iCloud (one CalDAV call). Failures stay on the row; the request still succeeds."""
    cal = session.get(Calendar, row.calendar_id) if row.calendar_id else None
    url = cal.icloud_url if cal else None
    if row.kind != "event" or not (url or row.icloud_href):
        return  # local-only
    row.needs_push = True
    cloud = cloud_for(request, sync.base_of(row.icloud_href or url))
    if cloud is None:
        row.push_error = "iCloud is not configured on the server"
        return
    sync.push_event(session, row, cloud, url)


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

    items = ev.list_items(session, user_id, d0, d1, w0, w1, tz)
    return {"items": items}


@router.post("", status_code=201)
def create_event(body: EventIn, request: Request, session: Session = Depends(get_session),
                 user_id: uuid.UUID = Depends(current_user_id)):
    cols = columns_or_422(body.model_dump(), user_tz(session, user_id))
    resolve_calendar(session, user_id, cols)
    row = Event(user_id=user_id, **cols)
    session.add(row)
    session.commit()  # saved locally first; iCloud trouble never loses the event
    push(request, session, row)
    session.commit()
    return ev.to_output(row)


@router.patch("/{event_id}")
def update_event(event_id: str, body: EventPatch, request: Request, session: Session = Depends(get_session),
                 user_id: uuid.UUID = Depends(current_user_id)):
    row = own_row(session, user_id, event_id)
    if row.edit_blocked:
        raise HTTPException(422, row.edit_blocked)
    data = {**ev.to_input(row), **body.model_dump(exclude_unset=True)}
    cols = columns_or_422(data, user_tz(session, user_id))
    resolve_calendar(session, user_id, cols)
    if row.icloud_href and cols["calendar_id"] != row.calendar_id:
        raise HTTPException(422, "moving an event to another calendar is not supported yet")
    for key, value in cols.items():
        setattr(row, key, value)
    session.commit()
    push(request, session, row)
    session.commit()
    return ev.to_output(row)


@router.delete("/{event_id}", status_code=204)
def delete_event(event_id: str, request: Request, session: Session = Depends(get_session),
                 user_id: uuid.UUID = Depends(current_user_id)):
    row = own_row(session, user_id, event_id)
    row.deleted_at = datetime.now(timezone.utc)  # kept until the delete reaches iCloud
    session.commit()
    push(request, session, row)  # removes the row once iCloud has deleted it
    session.commit()
    return Response(status_code=204)
