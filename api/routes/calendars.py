"""/api/calendars: the user's iCloud calendars and which one new events go to."""
import uuid

from fastapi import APIRouter, Depends, HTTPException, Request
from pydantic import BaseModel
from sqlalchemy import select
from sqlalchemy.orm import Session

from api.deps import cloud_for, current_user_id, get_session
from api.models import Calendar
from api.services import caldav_sync as sync

router = APIRouter(prefix="/api/calendars", tags=["calendars"])


def to_output(c: Calendar) -> dict:
    return {"id": str(c.id), "name": c.name, "is_default": c.is_default, "color": c.color}


@router.get("")
def list_calendars(session: Session = Depends(get_session), user_id: uuid.UUID = Depends(current_user_id)):
    cals = session.scalars(select(Calendar).where(Calendar.user_id == user_id).order_by(Calendar.name))
    return {"items": [to_output(c) for c in cals]}


@router.post("/refresh")
def refresh(request: Request, session: Session = Depends(get_session), user_id: uuid.UUID = Depends(current_user_id)):
    cloud = cloud_for(request, sync.ICLOUD_URL)
    if cloud is None:
        raise HTTPException(503, "iCloud is not configured on the server")
    skipped = sync.refresh_calendars(session, user_id, cloud)
    session.commit()
    return {**list_calendars(session, user_id), "skipped": skipped}


class CalendarPatch(BaseModel):
    is_default: bool


@router.patch("/{calendar_id}")
def update_calendar(calendar_id: uuid.UUID, body: CalendarPatch, session: Session = Depends(get_session),
                    user_id: uuid.UUID = Depends(current_user_id)):
    cal = session.scalar(select(Calendar).where(Calendar.id == calendar_id, Calendar.user_id == user_id))
    if cal is None:
        raise HTTPException(404, "Not found")
    if body.is_default:
        for other in session.scalars(select(Calendar).where(Calendar.user_id == user_id)):
            other.is_default = other.id == cal.id
    else:
        cal.is_default = False
    session.commit()
    return to_output(cal)
