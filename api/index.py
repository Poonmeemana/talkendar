"""FastAPI app. Vercel entry point; every route lives under /api.

Every /api/* path needs a valid login cookie except PUBLIC below (checked in middleware, so new
routes, /api/docs and unknown paths are covered automatically).
"""
from datetime import datetime, timezone

from fastapi import Depends, FastAPI, Request, Response
from fastapi.responses import JSONResponse
from pydantic import BaseModel
from sqlalchemy.orm import Session, sessionmaker

from api.db import default_sessionmaker
from api.deps import get_session
from api.routes import calendars, chat, events, sync
from api.services import auth

app = FastAPI(title="Talkendar API", docs_url="/api/docs", openapi_url="/api/openapi.json", redoc_url=None)
app.state.sessionmaker = None  # tests swap in their own
app.state.icloud = None  # tests swap in a fake iCloud factory
app.state.model = None  # tests swap in a fake Gemini

PUBLIC = {"/api/health", "/api/auth/login", "/api/auth/logout"}
app.include_router(events.router)
app.include_router(calendars.router)
app.include_router(sync.router)
app.include_router(chat.router)


def sessions() -> sessionmaker[Session]:
    return app.state.sessionmaker or default_sessionmaker()


def now() -> datetime:
    return datetime.now(timezone.utc)


@app.middleware("http")
async def require_login(request: Request, call_next):
    if request.url.path in PUBLIC:
        return await call_next(request)
    with sessions()() as session:
        user_id = auth.verify_cookie(session, request.cookies.get(auth.COOKIE), now())
    if user_id is None:
        return JSONResponse({"detail": "Not logged in"}, status_code=401)
    request.state.user_id = user_id
    return await call_next(request)


def set_cookie(response: Response, value: str) -> None:
    response.set_cookie(auth.COOKIE, value, max_age=int(auth.MAX_AGE.total_seconds()), path="/",
                        httponly=True, secure=True, samesite="lax")


def clear_cookie(response: Response) -> None:
    response.delete_cookie(auth.COOKIE, path="/", httponly=True, secure=True, samesite="lax")


@app.get("/api/health")
def health() -> dict:
    return {"ok": True}


class LoginBody(BaseModel):
    password: str


@app.post("/api/auth/login")
def login(body: LoginBody, response: Response, session: Session = Depends(get_session)):
    if not auth.configured():
        return JSONResponse({"detail": "Login is not configured on the server"}, status_code=503)
    t = now()
    status, until = auth.attempt_login(session, body.password, t)
    session.commit()
    if status == "locked":
        wait = max(1, int((until - t).total_seconds()))
        return JSONResponse({"detail": "Too many wrong tries. Try again later.", "retry_after": wait},
                            status_code=429, headers={"Retry-After": str(wait)})
    if status == "wrong":
        return JSONResponse({"detail": "Wrong password"}, status_code=401)
    set_cookie(response, auth.make_cookie(auth.get_owner(session), t))
    return {"ok": True}


@app.post("/api/auth/logout", status_code=204)
def logout(response: Response) -> None:
    clear_cookie(response)


@app.post("/api/auth/logout-all", status_code=204)
def logout_all(request: Request, response: Response, session: Session = Depends(get_session)) -> None:
    user = auth.get_owner(session)
    assert user.id == request.state.user_id
    auth.rotate_session_key(session, user)
    session.commit()
    clear_cookie(response)


@app.get("/api/auth/check", status_code=204)
def check() -> None:
    """204 if the cookie is valid (the middleware already checked). Used by the Next.js proxy."""
