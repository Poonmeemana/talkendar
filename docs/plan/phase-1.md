# Phase 1 — type it, see it on the iPhone

Goal: type one English sentence, confirm, and the event is in Talkendar and on the iPhone; events added
or changed on the iPhone show up in Talkendar. Tasks stay in Talkendar only (no iCloud).
The chat assistant (Gemini) is Phase 2.

Rules that shape it (CLAUDE.md): every request < 10 s, no background workers, sync on demand
(push on save; pull on app open and every 2 min while open), UTC storage, RRULE rows expanded only
for the visible range, every query filtered by `user_id`.

## Step 1 — Events API (no accounts needed)
- `GET /api/events?start=&end=` → occurrences in the range (all-day by local date, timed by UTC);
  recurring rows expanded with `dateutil.rrule` in the event's `timezone`. Excludes soft-deleted rows.
- `POST /api/events`, `PATCH /api/events/{id}`, `DELETE /api/events/{id}` (soft delete) for events and tasks;
  input shape = the parser's output. Pydantic validation mirrors the DB check constraint.
- Every query scoped to `request.state.user_id`; another user's id → 404.
- Tests: CRUD, range filtering, all-day vs timed edges, weekly BYDAY expansion across the range,
  user isolation.
- **Done.** `GET /api/events?from=YYYY-MM-DD&to=YYYY-MM-DD` takes local dates (user timezone, `to` exclusive,
  max 400 days). Code: `api/routes/events.py`, `api/services/events.py`. Verified read-only on Neon.

## Step 2 — Push to iCloud on save
- `api/services/caldav_sync.py`: event row ↔ iCalendar VEVENT (UTC times, all-day DATE values, RRULE, UID).
- On create/update/delete of an *event* (not a task): PUT/DELETE on the calendar's stored URL,
  store `icloud_href` / `icloud_etag`; use `If-Match` etag so an iPhone edit is not overwritten blindly.
- Calendar list stored once in `calendars` (URL on the account's own host, e.g. `p51-caldav.icloud.com`),
  so a save is one CalDAV call (~1–3 s), not discovery + call.
- If iCloud fails, the row is still saved and marked "not synced"; the next sync retries.
- Tests: ICS round-trip (timed, all-day, recurring, Thai titles); push logic against a fake CalDAV client.
- **Done.** `api/services/caldav_sync.py`, `api/routes/calendars.py`; migration 0003 (`needs_push`, `push_error`).
  Timed events go to iCloud with TZID (local wall time). Default calendar: ปฏิทิน until the owner picks one.
  Verified on the real account: create, read back, edit, iPhone-side edit not overwritten (412 → kept pending), delete.
  Discovery retries a calendar once and reports any it could not read (`skipped`), after one silent miss.
  Not supported yet: moving a synced event to another calendar (422).

## Step 3 — Pull from iCloud
- `POST /api/sync`: for each calendar, fetch changes since `calendars.sync_token`; insert/update rows by UID,
  soft-delete removed ones; retry unsynced local rows. First run imports the visible window only.
- Time budget: stop before ~8 s and return `more: true`; the client calls again.
- Conflict rule: newest change wins by `LAST-MODIFIED` / our `updated_at`.
- Tests against a fake CalDAV client + one manual check with the real iPhone.
- **Done.** `sync.pull()` + `POST /api/sync`; migration 0004 (`edit_blocked`). Lists changes per calendar
  (href + etag only, ~1.7 s), skips rows whose etag already matches (incl. our own push echoes), fetches the rest
  with one multiget REPORT per 100 (~1 s), deletes rows removed in iCloud; full listing when the token is lost.
  Budget 8 s; a calendar's token is saved only when complete. Loading objects one by one took 94 s for 261 events.
- Real account: 275 events imported in one call (8.3 s from the owner's PC); re-sync 0 changes in ~4 s; own push
  not re-downloaded; delete clean.
- Known limit: events with iPhone exceptions (EXDATE / moved occurrences) or unreadable RRULEs are imported but
  read-only (`edit_blocked`); the occurrences deleted on the iPhone still show in Talkendar until exceptions are supported.

## Step 4 — UI (look to be agreed with the owner first)
- Quick-add box: type → live parser preview ("Thu 23 Dec, 14:00–15:00, ที่ทำงาน") → Enter to save.
  Low-confidence input asks for a date instead of guessing (LLM fallback comes in Phase 2).
- Calendar view + edit/delete; calendar picker (default calendar remembered).
- TanStack Query; sync on open and every 2 min while the tab is visible.


- **Done.** Look agreed with the owner: the typing box is the main screen; Month is secondary (`/month`).
  Live preview card (parser), overlap warning against existing timed events, calendar chips with iCloud colors
  (picking one makes it the default, saved on the server), "Saved" toast with Undo for 10 s, 7-day strip with dots
  that filters the list, edit dialog (rename, move with a typed time, delete). Sync on open, on focus and every 2 min.
- Calendar colors come from iCloud (`calendar-color`) on calendar refresh.
- Verified in a real browser (phone size) against the real account: remember calendar, save, undo, overlap, filter,
  delete; test events cleaned up.
- Limits: repeating events can be renamed or deleted, but not re-timed, from Talkendar; tasks can't be marked done yet.

## Step 5 — Deploy and verify with the iPhone
- Vercel env vars set by the owner; production deploy; repeat the Phase 0 iPhone checks through the UI.

### Step 5 result (2026-12-09)
- **Done.** Deployed to production in two stages. First without iCloud credentials, verified logged out:
  every page 307 to /login; every /api/* route 401 except /api/health, /api/auth/login, /api/auth/logout;
  a forged cookie gets 401; 5 wrong passwords, then 429 with Retry-After ~15 min.
- Then iCloud credentials added and redeployed. Sync ran from the owner's browser (all 3 calendars have tokens).
- Owner's iPhone checklist passed: Add to Home Screen, quick add, Undo, event in iPhone Calendar, rename on
  the iPhone pulled back, delete removed it from the iPhone, last-picked calendar remembered.
- Vercel Production env: APP_PASSWORD, SESSION_SECRET, DATABASE_URL_POOLED, ICLOUD_USERNAME, ICLOUD_APP_PASSWORD
  (OWNER_USER_ID / TIMEZONE use the built-in defaults).

