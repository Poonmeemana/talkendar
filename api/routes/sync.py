"""/api/sync: pull iCloud changes and push pending local ones. Called on app open and every 2 min."""
import uuid

from fastapi import APIRouter, Depends, HTTPException, Request
from sqlalchemy.orm import Session

from api.deps import cloud_for, current_user_id, get_session
from api.services import caldav_sync as sync

router = APIRouter(prefix="/api/sync", tags=["sync"])


@router.post("")
def run_sync(request: Request, session: Session = Depends(get_session), user_id: uuid.UUID = Depends(current_user_id)):
    if cloud_for(request, sync.ICLOUD_URL) is None:
        raise HTTPException(503, "iCloud is not configured on the server")
    result = sync.pull(session, user_id, lambda base: cloud_for(request, base))
    session.commit()
    return result
