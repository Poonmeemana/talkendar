"""Gemini smoke test: one question, one fake tool, two round trips. Fake data only; never prints the key.

Tries both API styles: generateContent (functionDeclarations) and the newer Interactions API.
Usage: .venv/Scripts/python scripts/gemini_smoke_test.py
"""
import json
import os
import sys
import time
import urllib.error
import urllib.request
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import api.db  # noqa: E402,F401  (loads .env)

sys.stdout.reconfigure(encoding="utf-8")
KEY = os.environ.get("GEMINI_API_KEY", "")
MODEL = os.environ.get("GEMINI_MODEL", "gemini-3.5-flash-lite")
BASE = "https://generativelanguage.googleapis.com/v1beta"

QUESTION = "What do I have on Thursday 10/12? Today is Wednesday 9 December 2026."
SYSTEM = "You are a calendar assistant. Dates are DD/MM. Always use the tools for calendar facts. Answer briefly."
TOOL = {
    "name": "list_events",
    "description": "Events between two local days, inclusive.",
    "parameters": {"type": "object", "properties": {
        "from": {"type": "string", "description": "YYYY-MM-DD"},
        "to": {"type": "string", "description": "YYYY-MM-DD"}}, "required": ["from", "to"]},
}
FAKE_RESULT = {"items": [
    {"title": "Standup (fake)", "date": "2026-12-10", "start": "09:00", "end": "09:30"},
    {"title": "Lunch with Ann (fake)", "date": "2026-12-10", "start": "12:00", "end": "13:00"},
]}


def post(path: str, body: dict) -> tuple[int, dict, float]:
    req = urllib.request.Request(f"{BASE}/{path}", data=json.dumps(body).encode(),
                                 headers={"content-type": "application/json", "x-goog-api-key": KEY})
    t0 = time.perf_counter()
    try:
        with urllib.request.urlopen(req, timeout=30) as r:
            return r.status, json.loads(r.read()), time.perf_counter() - t0
    except urllib.error.HTTPError as e:
        try:
            data = json.loads(e.read())
        except Exception:
            data = {}
        return e.code, data, time.perf_counter() - t0


def err(data: dict) -> str:
    e = data.get("error", {})
    return f"{e.get('status', '')} {e.get('message', '')[:200]}".strip() or json.dumps(data)[:200]


def generate_content() -> None:
    print("\n== generateContent ==")
    contents = [{"role": "user", "parts": [{"text": QUESTION}]}]
    body = {"systemInstruction": {"parts": [{"text": SYSTEM}]}, "contents": contents,
            "tools": [{"functionDeclarations": [TOOL]}]}
    code, data, dt = post(f"models/{MODEL}:generateContent", body)
    if code != 200:
        print(f"call 1: HTTP {code} in {dt:.2f}s: {err(data)}")
        return
    content = data["candidates"][0]["content"]
    calls = [p["functionCall"] for p in content.get("parts", []) if "functionCall" in p]
    print(f"call 1: {dt:.2f}s, tool calls: {[(c['name'], c.get('args')) for c in calls]}")
    print(f"        tokens: {data.get('usageMetadata', {}).get('totalTokenCount')}")
    if not calls:
        print("        no tool call; text:", "".join(p.get("text", "") for p in content.get("parts", []))[:200])
        return
    contents += [content, {"role": "user", "parts": [
        {"functionResponse": {"name": c["name"], "id": c.get("id"), "response": FAKE_RESULT}} for c in calls]}]
    code, data, dt = post(f"models/{MODEL}:generateContent", {**body, "contents": contents})
    if code != 200:
        print(f"call 2: HTTP {code} in {dt:.2f}s: {err(data)}")
        return
    text = "".join(p.get("text", "") for p in data["candidates"][0]["content"].get("parts", []))
    print(f"call 2: {dt:.2f}s, answer: {text.strip()[:300]}")


def interactions() -> None:
    print("\n== Interactions API ==")
    tools = [{"type": "function", **TOOL}]
    code, data, dt = post("interactions", {"model": MODEL, "system_instruction": SYSTEM, "input": QUESTION,
                                          "tools": tools})
    if code != 200:
        print(f"call 1: HTTP {code} in {dt:.2f}s: {err(data)}")
        return
    steps = data.get("outputs") or data.get("steps") or []
    calls = [s for s in steps if s.get("type") == "function_call"]
    print(f"call 1: {dt:.2f}s, response keys: {sorted(data)}; tool calls: "
          f"{[(c.get('name'), c.get('arguments')) for c in calls]}")
    if not calls:
        print("        steps:", json.dumps(steps)[:300])
        return
    follow = {"model": MODEL, "previous_interaction_id": data.get("id"), "tools": tools,
              "input": [{"type": "function_result", "call_id": c.get("id"), "name": c.get("name"),
                         "result": FAKE_RESULT} for c in calls]}
    code, data2, dt = post("interactions", follow)
    if code != 200:
        print(f"call 2: HTTP {code} in {dt:.2f}s: {err(data2)}")
        return
    steps = data2.get("outputs") or data2.get("steps") or []
    texts = [s.get("text") or "" for s in steps if s.get("type") == "text"]
    print(f"call 2: {dt:.2f}s, answer: {' '.join(texts).strip()[:300] or json.dumps(steps)[:300]}")


if __name__ == "__main__":
    if not KEY:
        sys.exit("GEMINI_API_KEY is not set in .env")
    print(f"model: {MODEL}; key present ({len(KEY)} chars)")
    generate_content()
    interactions()
