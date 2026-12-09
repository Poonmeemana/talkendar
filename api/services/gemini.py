"""Gemini generateContent over plain HTTPS (standard library only; no SDK).

Stateless: every call sends the whole (short) conversation; nothing is kept at Google between calls.
The API key goes in the x-goog-api-key header, never in the URL, and is never logged.
"""
import json
import os
import socket
import urllib.error
import urllib.request

BASE = "https://generativelanguage.googleapis.com/v1beta"
DEFAULT_MODEL = "gemini-3.5-flash-lite"
_open = urllib.request.urlopen  # swapped in tests


class GeminiError(Exception):
    """kind: config | busy | timeout | rate_minute | rate_day | other"""

    def __init__(self, kind: str, detail: str = ""):
        super().__init__(f"{kind}: {detail}" if detail else kind)
        self.kind, self.detail = kind, detail


def configured() -> bool:
    return bool(os.environ.get("GEMINI_API_KEY"))


def model_name() -> str:
    return os.environ.get("GEMINI_MODEL") or DEFAULT_MODEL


def _classify(status: int, body: str) -> GeminiError:
    if status == 429:
        return GeminiError("rate_day" if "PerDay" in body else "rate_minute")
    if status in (500, 502, 503, 504):
        return GeminiError("busy", str(status))
    if status in (401, 403, 404) or (status == 400 and "API key" in body):
        return GeminiError("config", str(status))
    try:
        message = json.loads(body)["error"]["message"]
    except Exception:
        message = ""
    return GeminiError("other", f"{status} {message[:200]}".strip())


def call(contents: list, system: str, declarations: list, timeout: float) -> dict:
    """One generateContent call. Returns the candidate's content ({"role": "model", "parts": [...]})."""
    key = os.environ.get("GEMINI_API_KEY")
    if not key:
        raise GeminiError("config", "GEMINI_API_KEY is not set")
    body: dict = {"systemInstruction": {"parts": [{"text": system}]}, "contents": contents}
    if declarations:
        body["tools"] = [{"functionDeclarations": declarations}]
    req = urllib.request.Request(f"{BASE}/models/{model_name()}:generateContent", data=json.dumps(body).encode(),
                                 headers={"content-type": "application/json", "x-goog-api-key": key})
    try:
        with _open(req, timeout=timeout) as r:
            data = json.loads(r.read())
    except urllib.error.HTTPError as e:
        raise _classify(e.code, e.read().decode("utf-8", "replace")) from None
    except (TimeoutError, socket.timeout):
        raise GeminiError("timeout") from None
    except urllib.error.URLError as e:
        kind = "timeout" if isinstance(e.reason, (TimeoutError, socket.timeout)) else "busy"
        raise GeminiError(kind, type(e.reason).__name__) from None
    candidates = data.get("candidates") or []
    content = (candidates[0].get("content") if candidates else None) or {}
    return {"role": "model", "parts": content.get("parts", [])}
