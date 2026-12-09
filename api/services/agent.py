"""The calendar assistant: Gemini decides which calendar tools to call; the tools compute the facts.

Privacy: the model only ever sees the owner's messages and `agent_tools` output (titles and times; never
notes). Safety: no tool writes; the assistant cannot change the calendar.
Time: every request must finish in < 10 s, so the loop has a budget and each model call a cap.
"""
import time as _time
import uuid
from datetime import datetime, timedelta, timezone
from typing import Callable
from zoneinfo import ZoneInfo

from sqlalchemy.orm import Session

from api.services import agent_tools as tools
from api.services.gemini import GeminiError
from api.services.owner import user_tz

MAX_ROUNDS = 4  # model calls per question
MAX_TURNS = 11  # last 5 exchanges + the new question
MAX_CHARS = 2000
MAX_PROPOSALS = 10  # changes suggested per answer
MAX_CHIPS = 8  # events shown under an answer
DAILY_LIMIT = 20  # questions per owner per local day
CALL_CAP_S = 4.0  # longest single model call
MIN_CALL_S = 1.5  # don't start a model call with less time than this left
CUT_SHORT = "That took too long, so the answer was cut short. Try a narrower question."
CARDS_READY = "Here are the changes. Check each one and tap Confirm."
NO_ANSWER = "The assistant gave no answer. Try asking again."

Model = Callable[[list, str, list, float], dict]


class BadRequest(ValueError):
    pass


def system_prompt(now: datetime, tz_name: str) -> str:
    local = now.astimezone(ZoneInfo(tz_name))
    return f"""You are the assistant inside Talkendar, the owner's personal calendar.
Now: {local:%A %Y-%m-%d}, {local:%H:%M}, timezone {tz_name}. Tomorrow is {local + timedelta(days=1):%A %Y-%m-%d}.
Rules:
- Use the tools for every fact about the calendar. Never guess or invent events, dates or times.
- Numeric dates the owner types are DD/MM (23/12 is 23 December). Weeks start on Monday.
- In answers write dates like "Thu 10 Dec" and times in 24-hour form like "14:00".
- Tool ranges are inclusive local days in YYYY-MM-DD.
- Answer briefly in plain text. Use short "- " lists for several items, in date order. No tables, no headings.
- To add, change or delete, call propose_create / propose_update / propose_delete. They save nothing: the owner
  sees each one as a card and taps Confirm. Say the change is ready to confirm; never say it is done.
- Before changing or deleting, find the event_id with search_events or list_events. If several events match,
  ask which one.
- If a tool returns an error, fix the arguments and try again once."""


def _contents(messages: list) -> list:
    if not isinstance(messages, list) or not messages:
        raise BadRequest("messages must be a non-empty list")
    out = []
    for m in messages:
        role, text = (m or {}).get("role"), (m or {}).get("text")
        if role not in ("user", "assistant"):
            raise BadRequest("role must be user or assistant")
        if not isinstance(text, str) or not text.strip():
            raise BadRequest("each message needs text")
        if len(text) > MAX_CHARS:
            raise BadRequest(f"a message is longer than {MAX_CHARS} characters")
        out.append({"role": "user" if role == "user" else "model", "parts": [{"text": text.strip()}]})
    if out[-1]["role"] != "user":
        raise BadRequest("the last message must be from the user")
    out = out[-MAX_TURNS:]
    while out and out[0]["role"] != "user":
        out.pop(0)
    return out


def chat(session: Session, user_id: uuid.UUID, messages: list, model: Model, now: datetime | None = None,
         budget_s: float = 8.0, clock: Callable[[], float] = _time.monotonic) -> dict:
    contents = _contents(messages)
    now = now or datetime.now(timezone.utc)
    tz_name = user_tz(session, user_id)
    today = now.astimezone(ZoneInfo(tz_name)).date()
    system = system_prompt(now, tz_name)
    start = clock()
    used: list[str] = []
    proposals: list[dict] = []
    seen: list[dict] = []  # every event the tools showed the model, in order

    def done(reply: str) -> dict:
        return {"reply": reply, "used_tools": used, "proposals": proposals, "events": chips(reply, seen, proposals)}

    def ask() -> dict:
        retried = False
        while True:
            left = budget_s - (clock() - start)
            if left < MIN_CALL_S:
                return {}
            try:
                return model(contents, system, tools.DECLARATIONS, min(CALL_CAP_S, left))
            except GeminiError as e:
                if e.kind not in ("busy", "timeout") or retried:
                    raise
                retried = True

    for _ in range(MAX_ROUNDS):
        reply = ask()
        if not reply:
            return done(CARDS_READY if proposals else CUT_SHORT)
        parts = reply.get("parts") or []
        calls = [p["functionCall"] for p in parts if isinstance(p, dict) and p.get("functionCall")]
        if not calls:
            text = "".join(p.get("text", "") for p in parts if isinstance(p, dict) and not p.get("thought"))
            text = text.strip().lstrip(".:,;").strip()
            return done(text or NO_ANSWER)
        contents.append({"role": "model", "parts": parts})  # sent back unchanged (keeps thought signatures)
        responses = []
        for c in calls:
            name = c.get("name", "")
            used.append(name)
            result = tools.run(session, user_id, name, c.get("args") or {}, today=today)
            seen.extend(_items_in(result))
            if "proposal" in result:
                if len(proposals) >= MAX_PROPOSALS:
                    result = {"error": f"at most {MAX_PROPOSALS} changes per answer"}
                else:
                    proposals.append({"id": len(proposals) + 1, **result["proposal"]})
                    # the model sees only the summary (bodies and undo data stay in the browser)
                    result = {"proposal": len(proposals), "summary": result["proposal"]["summary"],
                              "status": "shown to the owner with Confirm / Cancel; nothing is saved until they confirm"}
            response = {"name": name, "response": result}
            if c.get("id"):
                response["id"] = c["id"]
            responses.append({"functionResponse": response})
        contents.append({"role": "user", "parts": responses})
    return done(CARDS_READY if proposals else CUT_SHORT)


def _items_in(result: dict) -> list[dict]:
    out = []
    for value in result.values():
        if isinstance(value, list):
            out += [v for v in value if isinstance(v, dict) and "id" in v and "title" in v]
    return out


def _chip(item: dict) -> dict:
    day = item.get("date") or (item.get("due") or "")[:10] or None
    return {"id": item["id"], "kind": item["kind"], "title": item["title"], "date": day,
            "start": item.get("start"), "all_day": bool(item.get("all_day"))}


def chips(reply: str, seen: list[dict], proposals: list[dict]) -> list[dict]:
    """Events to show under the answer: the ones it names, plus the ones its cards change."""
    text = reply.casefold()
    picked = [i for i in seen if i["title"].strip() and i["title"].casefold() in text]
    picked += [p["event"] for p in proposals if p.get("event")]
    out, keys = [], set()
    for item in picked:
        chip = _chip(item)
        key = (chip["id"], chip["date"])
        if key not in keys:
            keys.add(key)
            out.append(chip)
    return out[:MAX_CHIPS]


def local_day(now: datetime, tz_name: str):
    return now.astimezone(ZoneInfo(tz_name)).date()


def remaining(user, now: datetime) -> int:
    used = user.ask_count if user.ask_day == local_day(now, user.timezone) else 0
    return max(DAILY_LIMIT - used, 0)


def count_question(user, now: datetime) -> None:
    today = local_day(now, user.timezone)
    user.ask_count = (user.ask_count if user.ask_day == today else 0) + 1
    user.ask_day = today


def daily_reset(now: datetime, tz_name: str) -> str:
    """When the free daily limit resets (midnight Pacific), as HH:MM in the owner's timezone."""
    pacific = now.astimezone(ZoneInfo("America/Los_Angeles"))
    midnight = (pacific + timedelta(days=1)).replace(hour=0, minute=0, second=0, microsecond=0)
    return midnight.astimezone(ZoneInfo(tz_name)).strftime("%H:%M")
