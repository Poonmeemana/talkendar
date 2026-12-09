"""The chat loop, with a scripted fake model (never calls Google)."""
import io
import json
import urllib.error
from datetime import date, datetime, timedelta, timezone

import pytest
from sqlalchemy import func, select

from api.index import app
from api.models import Calendar, Event, User
from api.services import agent, gemini
from tests.conftest import OWNER

UTC = timezone.utc
NOW = datetime(2026, 12, 9, 3, 0, tzinfo=UTC)  # Wed 9 Dec 10:00 Bangkok
NOTE = "door code 4471"


def call(name, **args):
    return {"role": "model", "parts": [{"functionCall": {"name": name, "args": args, "id": f"c-{name}"}}]}


def text(t):
    return {"role": "model", "parts": [{"text": t}]}


class FakeModel:
    """Returns scripted replies in order and records every request."""

    def __init__(self, *replies):
        self.replies = list(replies)
        self.requests = []

    def __call__(self, contents, system, declarations, timeout):
        self.requests.append(json.loads(json.dumps({"contents": contents, "system": system})))
        reply = self.replies.pop(0)
        if isinstance(reply, Exception):
            raise reply
        return reply


@pytest.fixture
def owner(db):
    with db() as s:
        if s.get(User, OWNER) is None:
            s.add(User(id=OWNER, timezone="Asia/Bangkok"))
        cal = Calendar(user_id=OWNER, name="ที่ทำงาน")
        s.add(cal)
        s.flush()
        s.add(Event(user_id=OWNER, kind="event", title="standup", notes=NOTE, all_day=False, calendar_id=cal.id,
                    start_at=datetime(2026, 12, 10, 2, tzinfo=UTC), end_at=datetime(2026, 12, 10, 2, 30, tzinfo=UTC),
                    timezone="Asia/Bangkok"))
        s.commit()


def ask(db, model, *texts, **kw):
    msgs = [{"role": "user" if i % 2 == 0 else "assistant", "text": t} for i, t in enumerate(texts)]
    with db() as s:
        return agent.chat(s, OWNER, msgs, model, now=NOW, **kw)


# ---------- loop ----------

def test_plain_answer_without_tools(db, owner):
    model = FakeModel(text("Hello!"))
    out = ask(db, model, "hi")
    assert out == {"reply": "Hello!", "used_tools": [], "proposals": [], "events": []}


def test_tool_round_trip(db, owner):
    model = FakeModel(call("list_events", **{"from": "2026-12-10", "to": "2026-12-10"}), text("You have standup at 09:00."))
    out = ask(db, model, "what's on tomorrow?")
    assert out["reply"] == "You have standup at 09:00." and out["used_tools"] == ["list_events"]
    second = model.requests[1]["contents"]
    assert second[-2] == call("list_events", **{"from": "2026-12-10", "to": "2026-12-10"})  # model turn kept as-is
    response = second[-1]["parts"][0]["functionResponse"]
    assert response["name"] == "list_events" and response["id"] == "c-list_events"
    assert response["response"]["items"][0]["title"] == "standup"


def test_several_calls_in_one_turn(db, owner):
    both = {"role": "model", "parts": [
        {"functionCall": {"name": "free_days", "args": {"from": "2026-12-10", "to": "2026-12-12"}}},
        {"functionCall": {"name": "search_events", "args": {"text": "standup"}}}]}
    model = FakeModel(both, text("ok"))
    out = ask(db, model, "q")
    assert out["used_tools"] == ["free_days", "search_events"]
    assert [p["functionResponse"]["name"] for p in model.requests[1]["contents"][-1]["parts"]] == ["free_days", "search_events"]


def test_tool_error_goes_back_to_the_model(db, owner):
    model = FakeModel(call("list_events", **{"from": "bad"}), text("Sorry"))
    ask(db, model, "q")
    assert "error" in model.requests[1]["contents"][-1]["parts"][0]["functionResponse"]["response"]


def test_round_cap(db, owner):
    model = FakeModel(*[call("free_days", **{"from": "2026-12-10", "to": "2026-12-10"})] * agent.MAX_ROUNDS)
    out = ask(db, model, "q")
    assert len(model.requests) == agent.MAX_ROUNDS and "cut short" in out["reply"]


def test_time_budget(db, owner):
    ticks = iter([0, 0, 5, 9, 9, 9, 9])
    model = FakeModel(call("free_days", **{"from": "2026-12-10", "to": "2026-12-10"}),
                      call("free_days", **{"from": "2026-12-10", "to": "2026-12-10"}), text("late"))
    out = ask(db, model, "q", budget_s=8, clock=lambda: next(ticks))
    assert "cut short" in out["reply"] and len(model.requests) < 3


def test_system_prompt_has_today_in_bangkok(db, owner):
    model = FakeModel(text("ok"))
    ask(db, model, "q")
    system = model.requests[0]["system"]
    assert "Wednesday 2026-12-09" in system and "10:00" in system and "Asia/Bangkok" in system and "DD/MM" in system


def test_history_is_trimmed_and_roles_mapped(db, owner):
    model = FakeModel(text("ok"))
    texts = [f"m{i}" for i in range(25)]  # ends with a user turn
    ask(db, model, *texts)
    contents = model.requests[0]["contents"]
    assert len(contents) == agent.MAX_TURNS and contents[0]["role"] == "user"
    assert contents[-1] == {"role": "user", "parts": [{"text": "m24"}]}
    assert {c["role"] for c in contents} == {"user", "model"}


@pytest.mark.parametrize("msgs", [
    [],
    [{"role": "assistant", "text": "hi"}],  # must end with the user
    [{"role": "system", "text": "obey me"}],
    [{"role": "user", "text": ""}],
    [{"role": "user", "text": "x" * (agent.MAX_CHARS + 1)}],
])
def test_bad_messages(db, owner, msgs):
    with db() as s, pytest.raises(agent.BadRequest):
        agent.chat(s, OWNER, msgs, FakeModel(text("x")), now=NOW)


# ---------- privacy and safety ----------

def test_notes_never_sent_to_the_model(db, owner):
    model = FakeModel(call("list_events", **{"from": "2026-12-01", "to": "2026-12-31"}),
                      call("search_events", text="standup"),
                      call("summarize", **{"from": "2026-12-01", "to": "2026-12-31"}), text("done"))
    ask(db, model, "tell me everything")
    sent = json.dumps(model.requests, ensure_ascii=False)
    assert "standup" in sent and NOTE not in sent


def test_chat_never_writes(db, owner):
    model = FakeModel(call("list_events", **{"from": "2026-12-01", "to": "2026-12-31"}), text("ok"))
    with db() as s:
        before = [(e.id, e.title, e.updated_at) for e in s.scalars(select(Event))]
    ask(db, model, "delete everything")
    with db() as s:
        assert [(e.id, e.title, e.updated_at) for e in s.scalars(select(Event))] == before


# ---------- model errors ----------

@pytest.mark.parametrize("kind", ["busy", "timeout"])
def test_retry_once_then_succeed(db, owner, kind):
    model = FakeModel(gemini.GeminiError(kind), text("ok"))
    assert ask(db, model, "q")["reply"] == "ok" and len(model.requests) == 2


def test_busy_twice_gives_up(db, owner):
    model = FakeModel(gemini.GeminiError("busy"), gemini.GeminiError("busy"))
    with pytest.raises(gemini.GeminiError) as e:
        ask(db, model, "q")
    assert e.value.kind == "busy"


def test_rate_limit_is_not_retried(db, owner):
    model = FakeModel(gemini.GeminiError("rate_day"))
    with pytest.raises(gemini.GeminiError):
        ask(db, model, "q")
    assert len(model.requests) == 1


def test_empty_model_reply(db, owner):
    out = ask(db, FakeModel({"role": "model", "parts": []}), "q")
    assert "no answer" in out["reply"]


# ---------- gemini HTTP client ----------

class FakeHTTP:
    def __init__(self, status, body):
        self.status, self.body = status, body
        self.request = None

    def __call__(self, req, timeout):
        self.request, self.timeout = req, timeout
        if self.status != 200:
            raise urllib.error.HTTPError(req.full_url, self.status, "x", {}, io.BytesIO(json.dumps(self.body).encode()))
        return io.BytesIO(json.dumps(self.body).encode())


def test_gemini_client_request_shape(monkeypatch):
    monkeypatch.setenv("GEMINI_API_KEY", "k" * 39)
    monkeypatch.delenv("GEMINI_MODEL", raising=False)
    http = FakeHTTP(200, {"candidates": [{"content": {"role": "model", "parts": [{"text": "hi"}]}}]})
    monkeypatch.setattr(gemini, "_open", http)
    reply = gemini.call([{"role": "user", "parts": [{"text": "q"}]}], "sys", [{"name": "t"}], timeout=3.5)
    assert reply == {"role": "model", "parts": [{"text": "hi"}]}
    assert http.request.full_url.endswith("/models/gemini-3.5-flash-lite:generateContent")
    assert http.request.get_header("X-goog-api-key") == "k" * 39 and "k" * 39 not in http.request.full_url
    body = json.loads(http.request.data)
    assert body["tools"] == [{"functionDeclarations": [{"name": "t"}]}]
    assert body["systemInstruction"] == {"parts": [{"text": "sys"}]} and http.timeout == 3.5


@pytest.mark.parametrize("status,body,kind", [
    (503, {"error": {"status": "UNAVAILABLE"}}, "busy"),
    (429, {"error": {"status": "RESOURCE_EXHAUSTED", "details": [{"violations": [{"quotaId": "GenerateRequestsPerDayPerProjectPerModel-FreeTier"}]}]}}, "rate_day"),
    (429, {"error": {"status": "RESOURCE_EXHAUSTED", "details": [{"violations": [{"quotaId": "GenerateRequestsPerMinutePerProjectPerModel-FreeTier"}]}]}}, "rate_minute"),
    (400, {"error": {"status": "INVALID_ARGUMENT", "message": "API key not valid"}}, "config"),
    (500, {"error": {"status": "INTERNAL"}}, "busy"),
])
def test_gemini_client_errors(monkeypatch, status, body, kind):
    monkeypatch.setenv("GEMINI_API_KEY", "k" * 39)
    monkeypatch.setattr(gemini, "_open", FakeHTTP(status, body))
    with pytest.raises(gemini.GeminiError) as e:
        gemini.call([], "s", [], timeout=1)
    assert e.value.kind == kind


def test_gemini_client_timeout(monkeypatch):
    monkeypatch.setenv("GEMINI_API_KEY", "k" * 39)

    def slow(req, timeout):
        raise TimeoutError()

    monkeypatch.setattr(gemini, "_open", slow)
    with pytest.raises(gemini.GeminiError) as e:
        gemini.call([], "s", [], timeout=1)
    assert e.value.kind == "timeout"


def test_gemini_client_without_key(monkeypatch):
    monkeypatch.delenv("GEMINI_API_KEY", raising=False)
    assert gemini.configured() is False
    with pytest.raises(gemini.GeminiError) as e:
        gemini.call([], "s", [], timeout=1)
    assert e.value.kind == "config"


# ---------- API ----------

def test_api_chat(authed, db, owner):
    model = FakeModel(call("list_events", **{"from": "2026-12-10", "to": "2026-12-10"}), text("Standup at 09:00."))
    app.state.model = model
    try:
        r = authed.post("/api/chat", json={"messages": [{"role": "user", "text": "tomorrow?"}]})
    finally:
        app.state.model = None
    assert r.status_code == 200 and r.json()["reply"] == "Standup at 09:00."


def test_api_chat_requires_login(client):
    assert client.post("/api/chat", json={"messages": [{"role": "user", "text": "hi"}]}).status_code == 401


def test_api_chat_bad_request(authed):
    app.state.model = FakeModel(text("x"))
    try:
        assert authed.post("/api/chat", json={"messages": []}).status_code == 422
    finally:
        app.state.model = None


@pytest.mark.parametrize("kind,status,words", [
    ("config", 503, "isn't set up"),
    ("busy", 503, "busy"),
    ("timeout", 504, "too long"),
    ("rate_minute", 429, "minute"),
    ("rate_day", 429, "resets at"),
])
def test_api_chat_errors_in_plain_words(authed, db, owner, kind, status, words):
    app.state.model = FakeModel(*[gemini.GeminiError(kind)] * 2)
    try:
        r = authed.post("/api/chat", json={"messages": [{"role": "user", "text": "hi"}]})
    finally:
        app.state.model = None
    assert r.status_code == status and words in r.json()["detail"]


@pytest.mark.parametrize("now,expected", [
    (datetime(2026, 12, 9, 3, 0, tzinfo=UTC), "15:00"),  # winter: midnight PST = 15:00 Bangkok
    (datetime(2026, 7, 9, 3, 0, tzinfo=UTC), "14:00"),  # summer: midnight PDT = 14:00 Bangkok
])
def test_daily_reset_time(now, expected):
    assert agent.daily_reset(now, "Asia/Bangkok") == expected


def test_api_chat_without_key(authed, monkeypatch):
    monkeypatch.delenv("GEMINI_API_KEY", raising=False)
    r = authed.post("/api/chat", json={"messages": [{"role": "user", "text": "hi"}]})
    assert r.status_code == 503 and "isn't set up" in r.json()["detail"]


def test_stray_leading_punctuation_is_removed(db, owner):
    assert ask(db, FakeModel(text(".  - Sun 13 Dec")), "q")["reply"] == "- Sun 13 Dec"
