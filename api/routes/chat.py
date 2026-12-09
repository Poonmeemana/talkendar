"""/api/chat: ask the calendar a question. The browser keeps the conversation and sends it each time."""
import uuid
from datetime import datetime, timezone

from fastapi import APIRouter, Depends, HTTPException, Request
from pydantic import BaseModel
from sqlalchemy.orm import Session

from api.deps import current_user_id, get_session
from api.models import User
from api.services import agent, gemini
from api.services.owner import ensure_owner, user_tz

router = APIRouter(prefix="/api/chat", tags=["chat"])
NOT_SET_UP = "The assistant isn't set up: GEMINI_API_KEY is missing or not valid on the server."


class Message(BaseModel):
    role: str
    text: str


class ChatIn(BaseModel):
    messages: list[Message]


def _user(session: Session, user_id: uuid.UUID) -> User:
    return session.get(User, user_id) or ensure_owner(session)


@router.get("/quota")
def quota(session: Session = Depends(get_session), user_id: uuid.UUID = Depends(current_user_id)):
    return {"limit": agent.DAILY_LIMIT, "remaining": agent.remaining(_user(session, user_id), datetime.now(timezone.utc))}


@router.post("")
def ask(body: ChatIn, request: Request, session: Session = Depends(get_session),
        user_id: uuid.UUID = Depends(current_user_id)):
    model = request.app.state.model or (gemini.call if gemini.configured() else None)
    if model is None:
        raise HTTPException(503, NOT_SET_UP)
    if agent.remaining(_user(session, user_id), datetime.now(timezone.utc)) <= 0:
        session.rollback()
        raise HTTPException(429, f"You've used today's {agent.DAILY_LIMIT} questions. More tomorrow.")
    try:
        out = agent.chat(session, user_id, [m.model_dump() for m in body.messages], model)
    except agent.BadRequest as e:
        raise HTTPException(422, str(e)) from None
    except gemini.GeminiError as e:
        now = datetime.now(timezone.utc)
        status, detail = {
            "config": (503, NOT_SET_UP),
            "busy": (503, "The assistant is busy right now. Try again in a minute."),
            "timeout": (504, "The assistant took too long to answer. Try again."),
            "rate_minute": (429, "Too many questions this minute (free limit). Try again in a minute."),
            "rate_day": (429, f"Today's free limit is used up. It resets at "
                              f"{agent.daily_reset(now, user_tz(session, user_id))}."),
        }.get(e.kind, (502, "The assistant had a problem. Try again."))
        raise HTTPException(status, detail) from None
    finally:
        session.rollback()  # the assistant never writes events
    user = _user(session, user_id)  # only the question counter is saved
    agent.count_question(user, datetime.now(timezone.utc))
    session.commit()
    return {**out, "remaining": agent.remaining(user, datetime.now(timezone.utc))}
