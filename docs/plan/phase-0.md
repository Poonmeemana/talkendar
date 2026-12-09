# Phase 0 — foundation

Goal: a repo that runs locally and on Vercel, a tested English parser, a DB schema ready for multi-user, and proof that iCloud CalDAV works with the owner's account. No real UI yet.

Scope reminders (see CLAUDE.md): single user, English only, `user_id` on every table, iCloud credentials from `.env`.

## Step 1 — Scaffold (no accounts needed)
- `git init`, `.gitignore` (node, Python, `.env*` except `.env.example`), `.env.example`.
- Next.js App Router + TypeScript + Tailwind at the repo root; vitest with one sample test; `npm test` runs vitest.
- FastAPI app in `api/index.py` with `GET /api/health` → `{"ok": true}`. Routes are declared with the `/api` prefix.
- Python 3.12 pinned (`.python-version`), `requirements.txt`, pytest with a health test.
- Local dev: `next.config` rewrites `/api/:path*` → `http://127.0.0.1:8000/api/:path*` in development only.
- Done when: `npm test`, `pytest`, `npm run build` pass, and `/api/health` answers through the Next dev server.

## Step 2 — English parser (`lib/parser.ts`, no accounts needed)
- `parse(text, now, tz = "Asia/Bangkok")` returns
  `{ kind: "event" | "task", title, start, end, allDay, rrule, due, priority, confidence }` (timed values are UTC ISO strings; all-day values and date-only dues are local `YYYY-MM-DD`, all-day end exclusive). **Done.**
- `chrono-node` English, with custom rules on top:
  - numeric dates are always `DD/MM` / `DD/MM/YYYY` (never US order); a past `DD/MM` rolls to next year
  - shorthands: `tmr`/`tmrw`, `tdy`, `next Fri`, `this Sat`
  - times: `2pm`, `2:30pm`, `14:00`, `noon`, ranges like `2-4pm`; default duration 1 h, no time → all-day
  - recurrence: `every Mon Wed`, `every day`, `every week`, `weekdays` → RRULE
  - tasks: `by Fri` → task with due date; `!high` / `!med` / `!low` → priority
  - title = input with the date/time/recurrence/priority words removed
  - `confidence` low when nothing date-like was found (LLM fallback hook comes later)
- Tests: 70+ phrases in `tests/parser.test.ts`, with a fixed `now` (Wed 9 Dec 2026 10:00 Bangkok) and zone.
- Known limits: `at 7` means 7am; `next Fri` said on a Wednesday is the Friday of next week (chrono's reading).

## Step 3 — Database (needs: Neon account)
- SQLAlchemy 2 models: `users`, `calendars`, `events` (title, notes, start/end UTC, all_day, rrule, kind, due, priority, iCloud UID/href/etag), each with `user_id`.
- Alembic initial migration; owner row seeded from `OWNER_USER_ID` by `scripts/db_setup.py`.
- Events: timed = `start_at`/`end_at` (UTC); all-day = `start_date`/`end_date` (local, end exclusive); tasks have no start, only `due_at`/`due_date`. A check constraint enforces these shapes.
- App uses `DATABASE_URL_POOLED` (Neon pooler); migrations use the direct `DATABASE_URL`.
- **Done:** migrated on Neon (Singapore, Postgres 18); schema matches models; check constraint verified on Postgres.
- **User action:** create a free Neon project and paste the connection string into `.env` as `DATABASE_URL`.

## Step 4 — iCloud smoke test (needs: app-specific password)
- `scripts/icloud_smoke_test.py`: connect to `https://caldav.icloud.com`, list calendars, create → read → delete one test event. Never prints the password.
- **User action:** create an app-specific password at appleid.apple.com, put `ICLOUD_USERNAME` and `ICLOUD_APP_PASSWORD` in `.env`.
- **Done.** Results: sign-in works; 4 calendars (3 VEVENT, 1 VTODO list named with a ⚠️); create/read/delete works; sync-token works.
- Timing: each CalDAV call takes ~1–3 s (sign-in ~2 s, calendar discovery ~1.5 s, write ~3 s). To stay under 10 s per request,
  store calendar URLs in `calendars.icloud_url` (skip discovery) and pull with sync tokens.
- Tasks: the only VTODO list is iCloud's legacy one (⚠️ marker), which upgraded iPhone Reminders does not read. - Verified with the real iPhone (`scripts/icloud_manual_check.py`): event pushed from here appeared on the phone; event added on the phone was picked up by a sync-token fetch (as NEW, only that object); both deleted.
- Calendars live on a per-account host (e.g. `p51-caldav.icloud.com`), not `caldav.icloud.com`: open saved calendar URLs with a client on that host.
- **Decided (owner):** tasks live in Talkendar only for now (no iCloud sync); revisit later.

## Step 5 — Preview deploy (needs: Vercel account)
- **Done.** Vercel Services (beta, free on Hobby) in `vercel.json`: service `web` (Next.js, root `.`) and service `api`
  (FastAPI, root `.`, entrypoint `api.index:app`). Rewrites send `/api/(.*)` to `api` (full path kept) and the rest to `web`.
  Repo layout unchanged; helper modules under `/api` do not become separate functions.
- `regions: ["sin1"]` (Singapore, next to Neon). First deploy defaulted to `iad1` (Washington) before this was set.
- `.vercelignore` keeps `.env*`, `.venv`, `node_modules` out of uploads. Python bundle ~39 MB (limit 500 MB).
- Previews are behind Vercel Authentication. The production domain `talkendar.vercel.app` is public (placeholder + `/api/health` only).
- Local dev unchanged (`next dev` + uvicorn); `vercel dev --local` should also run both services but is untested.
- Not done yet: Vercel env vars (no endpoint needs them yet) and access control for production (see open questions).
