# Phase 2 — ask your calendar

Goal: ask the calendar in plain English instead of scrolling: "summary of December", "which days are
free next week", "when is my next dentist", "move gym on Friday to 8am". A Gemini model answers by
calling calendar tools. It can suggest adding, changing or deleting events, but nothing is written until
the owner taps Confirm.

Rules that shape it (CLAUDE.md):
- $0: Gemini API free tier only (no credit card, no billing account).
- Every request < 10 s; no background work, no long polling, no streaming that outlives a request.
- The model sees event titles and times only, never notes. Google's free tier states
  "Content used to improve our products", so this is a hard rule, enforced in code and tested.
- The assistant never writes data. Write tools only return a proposal; the browser saves it through the
  existing events API (which also pushes to iCloud) after the owner confirms.
- Every query filtered by `user_id`.

Facts checked on Google's docs (2026-12-09; ai.google.dev now redirects to aistudio.google.com/docs):
- Free-tier text models include `gemini-3.5-flash-lite` (recommended for new projects, "optimized for
  high-volume agentic tasks"), `gemini-3.6-flash`, `gemini-3.8-flash`, `gemini-4-hydrogen`.
- Free-tier request limits for these models are not on the docs page; they are shown per project at
  aistudio.google.com/rate-limit. Daily limits reset at midnight Pacific time.
- Function calling supports several calls in one turn, and modes auto / any / none / validated.
  The docs now show it on the newer Interactions API (`/v1beta/interactions`, header `x-goog-api-key`).
  Python SDK import is `from google import genai`.

## Step 0 — Key and smoke test (owner + me)
- Owner: create a free API key in Google AI Studio (no card), put `GEMINI_API_KEY` in `.env`, and later in
  Vercel (Production). Check the project's free-tier limits on the rate-limit page.
- `GEMINI_MODEL` env var, default `gemini-3.5-flash-lite`, so the model can change without a deploy of code.
- `scripts/gemini_smoke_test.py`: one request with one fake tool; prints latency, the tool call it got back,
  and whether a follow-up with the tool result returns text. Fake data only.
- Decide from the result: official SDK (`google-genai`) vs. plain HTTPS calls. Pick the one with the smaller
  deploy and simpler code; add one dependency at most, with a one-line reason.

- **Done (2026-12-09).** `scripts/gemini_smoke_test.py` (fake events only). Both `generateContent`
  (`functionDeclarations` / `functionCall` / `functionResponse`) and the Interactions API work with
  `gemini-3.5-flash-lite`; the model called `list_events` with the right dates and answered from the result.
- Speed: usually 0.8–0.9 s per call, but first calls took 8.7–10.4 s once and one call got
  `503 UNAVAILABLE` ("high demand"). Step 2 must cap each model call (~4 s), retry once, and fail with a
  plain message, to stay under 10 s.
- **Decision:** `generateContent` over plain HTTPS with Python's standard library: no new dependency, and
  stateless (the browser sends the conversation; nothing is stored at Google between calls, unlike the
  Interactions API's `previous_interaction_id`). No SDK.

- Free-tier limits for `gemini-3.5-flash-lite` (AI Studio, owner's project, 2026-12-09): 15 requests/min,
  250K tokens/min, 500 requests/day (resets midnight Pacific = 15:00 Bangkok). A question takes ~2–4
  requests, so ~125–250 questions a day; no daily counter needed. On 429, say whether it's the per-minute
  or the daily limit.

## Step 1 — Calendar tools (plain Python, no AI)
Deterministic answers come from code, not from the model. Each tool takes local dates in the owner's
timezone and returns small JSON built by one serializer, `for_model(item)`: id, kind, title, start, end,
all_day, calendar name, recurring, due, priority. No notes, no iCloud ids.
- `list_events(from, to)`: occurrences in range (reuses the existing expansion), capped (e.g. 200 items)
  with a "truncated" flag.
- `search_events(text, from?, to?)`: title contains text; default range: past 1 year to next 1 year.
- `free_days(from, to)`: days with no timed and no all-day events.
- `free_slots(from, to, minutes, day_start="08:00", day_end="20:00")`: gaps of at least `minutes`.
- `summarize(from, to)`: counts per calendar and per weekday, busiest days, all-day spans, the list itself
  when short. The model writes the summary from these facts.
- Tests: each tool on fixed data (incl. recurring and all-day across days), Bangkok day edges, user isolation,
  and a test that seeds notes and asserts they never appear in any tool output.

- **Done.** `api/services/agent_tools.py`: `run(session, user_id, name, args)` + `DECLARATIONS` (JSON schemas
  for the model). Ranges are inclusive local days (max 366; free_slots max 31). Bad input returns
  `{"error": ...}` instead of raising. The range query moved to `events.list_items()` (shared with
  `GET /api/events`); `user_tz` moved to `services/owner.py`.
- 27 tests; deliberate bugs (leaking notes, tasks making a day busy, no per-user filter) were each caught.
- Real data, read-only: each tool 0.2–0.5 s once connected; the first query of a request pays ~1–3 s to
  connect to Neon. Outputs are 0.4–4.7k characters.

## Step 2 — `POST /api/chat` (agent loop)
- Body: `{messages: [...]}` from the browser (the conversation lives in the browser, not the database, and
  is cut to the last ~10 turns). Response: `{reply, proposals: [...], used_tools: [...]}`.
- System prompt: today's date and weekday in the owner's timezone, DD/MM dates, 24-hour times, answer
  briefly, use tools for any fact about the calendar, never invent events.
- Loop: model → tool calls run locally → model, at most 4 rounds and an ~8 s budget; if time runs out,
  return what is known and say the answer was cut short.
- Errors in plain words: no key ("The assistant isn't set up"), 429 ("Free daily limit reached; try again
  after 15:00 Bangkok time"), timeout.
- Tests with a scripted fake model: tool routing, round cap, budget, errors, and a privacy test that
  inspects every request sent to the fake model for notes.

- **Done.** `api/services/gemini.py` (HTTPS client: key in header, errors sorted into config / busy /
  timeout / rate_minute / rate_day / other), `api/services/agent.py` (loop: max 4 model calls, 8 s budget,
  each call capped at 4 s, one retry on busy/timeout, last 11 messages, 2000 chars each),
  `api/routes/chat.py` (`POST /api/chat`; plain-English errors; 429 for limits with the reset time in
  Bangkok time; the session is rolled back, so a chat can't write).
- 40 tests with a scripted fake model; deliberate bugs (no retry, no budget, no round cap, dropped call ids,
  no date in the prompt) were each caught. Tests never reach Google (`GEMINI_API_KEY` removed in conftest).
- Real Gemini on fake in-memory events: 4 questions answered in 1.6–2.5 s each, right tool each time,
  notes never sent.

## Step 3 — Proposals and Confirm
- Write tools: `propose_create(sentence or fields)`, `propose_update(event_id, changes)`,
  `propose_delete(event_id)`. They validate (event exists, belongs to the owner, not `edit_blocked`,
  repeating events can't be re-timed — same rules as the edit dialog) and return a proposal. No database
  write; a test asserts the database is unchanged after any chat.
- The browser shows each proposal as a card ("Move gym, Fri 11 Dec 07:00 → 08:00") with Confirm / Cancel.
  Confirm calls the existing POST/PATCH/DELETE, so iCloud push, Undo toast and conflict rules all apply.
- Create proposals go through the same parser as quick add where possible, so dates mean the same thing.

- **Done.** `propose_create` / `propose_update` / `propose_delete` in `agent_tools.py`. Each checks the
  event is the owner's, not `edit_blocked`, and (for repeating events) only renamed; then runs the events
  API's own validation, so a confirmed card is accepted. A proposal = `{id, action, event_id, body, summary}`;
  the browser sends `body` to POST/PATCH or calls DELETE on Confirm. The model only sees the summary and
  "nothing is saved until they confirm". Max 5 cards per answer. Out of time with cards ready → "Here are
  the changes…".
- 31 tests (incl. confirmed bodies accepted by the real API); deliberate bugs (a proposal that saves,
  ignoring iPhone-only events, skipping the owner check, re-timing repeats, skipping validation) each caught.
- Real Gemini on fake events (`scripts/assistant_fake_check.py`): move / add / delete gave the right card in
  1.8–3.2 s; "cancel all work meetings next week" gave both cards; nothing written; notes never sent.
- Proposal create bodies use fields, not the quick-add parser (the parser runs in the browser).

## Step 4 — UI (look to be agreed with the owner first)
- **Decided (owner, 2026-12-09): the same typing box.** A sentence that reads as a
  question ("what…", "which…", "summary of…", or ends with "?") shows an "Ask" preview instead of an event
  preview; Enter asks. Answers appear under the box above Upcoming, with proposal cards.
- The preview must make the mode obvious (event vs. Ask), with a one-tap switch when it guessed wrong.
- Rejected: a separate Chat screen next to Month (one more tap and screen).

- **Ask-or-add rules (owner, 2026-12-09)**, `lib/ask.ts`, 45 tests:
  1. ends with "?" → ask; 2. starts with what/which/when/where/who/how/is/are/can → ask;
  3. summary/summarize → ask; 4. reschedule/delete/cancel/rename → ask;
  5. do/show/find/list + I/we/you/me/my → ask;
  6. change/move + the title of an upcoming event (next 60 days) → ask, otherwise event ("change oil sat");
  7. do/show/find/list otherwise → ask only if the parser found no date/time; 8. everything else → event.
  The preview has "Ask instead" / "Add as event instead" to override.
- **Owner additions:** 3+ deletes in one answer become one card that lists every event and needs a second
  confirm; chips under each answer (events the answer names + events its cards change; max 8) open the
  event; "N questions left today" with a 20/day cap per owner, counted on the owner's local day, only for
  answered questions (migration 0005: `users.ask_day`, `ask_count`; `GET /api/chat/quota`).
- **Done.** `components/assistant.tsx` (conversation, chips, cards), Ask card in `quick-add.tsx`. Cards carry
  `undo` data (old values for changes, a recreate body for deletes; browser only, never sent to the model), so
  Confirm shows the usual toast with Undo. Max 10 cards per answer.
- Verified in a phone-size browser with the real model on a throwaway database of fake events (iCloud off):
  detection, free days answer, move card → Confirm → Undo, chip opens the event, 4-event delete with second
  confirm → Undo restores all 4; quota counted down 20 → 17.

## Step 5 — Parser fallback (small)
- CLAUDE.md allows the model for low-confidence quick-add input. When the parser can't find a date, the
  preview offers "Read with AI"; it sends only the typed sentence and today's date, and gets back the same
  shape as the parser (structured output). The owner still sees the preview and presses Enter.

## Step 6 — Deploy and verify
- `GEMINI_API_KEY` (and `GEMINI_MODEL` if not the default) in Vercel Production; deploy; owner tries on the
  iPhone: "summary of December", "which days are free next week", "when is my next <event>", one confirmed
  change and one cancelled change, then checks iPhone Calendar.

## Not in Phase 2
- Voice input, notes in answers, multiple users, chat history saved on the server, reminders.

### Step 6 result (2026-12-09)
- `GEMINI_API_KEY` added to Vercel Production by the owner; migration 0005 applied to Neon; deployed;
  `/api/chat` and `/api/chat/quota` return 401 when logged out.
- Owner's iPhone checklist passed (Ask card, answers with chips, ask-or-add, move with Confirm + Undo synced to
  iPhone Calendar, delete, question counter).
- Owner feedback: questions and answers piled up above the calendar. **Decided:** show only the latest question
  and answer; earlier ones fold under "Show N earlier" (still sent as context; kept mounted so a confirmed card
  can't be confirmed twice); "New question" clears all. `lib/conversation.ts` + tests; checked in a browser
  with faked answers.

