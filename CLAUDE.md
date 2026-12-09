# Talkendar — smart web calendar

A web calendar you talk to. Adding an event on the iPhone takes too many taps; here you type one short English sentence (`meeting at 23/12 2pm`, `gym every Mon Wed 7am`, `pay rent by Fri !high`) and it's done. Events sync two-way with the iPhone Calendar (via iCloud CalDAV). Instead of scrolling, you ask the calendar questions like "summary of December" or "which days are free", and a chat assistant answers using calendar tools.

## Scope (current)
- **Single user** (the owner). No login system and no stored passwords yet: iCloud Apple ID + app-specific password come from `.env`.
- **Multi-user later without a rewrite:** every table has a `user_id` column, and every query filters by it. For now it is a fixed owner id from `.env`.
- **Login:** one password (`APP_PASSWORD`) + signed 90-day cookie (`tk_session`, key `SESSION_SECRET` + per-user `session_key`). FastAPI middleware guards every `/api/*` except `/api/health`, `/api/auth/login`, `/api/auth/logout`; `proxy.ts` guards pages by asking `/api/auth/check` on the site's own origin (Vercel service bindings are not available to the proxy). New API routes are protected automatically.
- **English input only.** No Thai parsing, no Buddhist-era years.

## Stack (do not change without asking)
- Frontend: Next.js (App Router, TypeScript) + shadcn/ui + Tailwind + TanStack Query
- Backend: FastAPI (Python 3.12) deployed on Vercel as Python serverless functions under `/api`
- Database: PostgreSQL on Neon (free tier), SQLAlchemy 2 + Alembic
- iCloud sync: Python `caldav` + `icalendar` libraries
- NL date parsing: `chrono-node` (English) in the browser + small custom rules (DD/MM, recurrence, tasks); LLM fallback only for low-confidence input
- AI: Gemini API free tier (tool calling + structured output)
- Hosting: Vercel Hobby. No Redis, no always-on worker, no paid services.

## Hard rules
- **Must run at $0/month.** Never add a service that needs a credit card or an always-on server.
- Serverless: every API request must finish fast (aim < 10 s). No background threads, no long polling.
- Sync on demand: push to iCloud on save; pull iCloud changes on app open and every 2 min while open.
- Store all times in UTC; convert with the user's timezone (default `Asia/Bangkok`). Numeric dates are always `DD/MM` (or `DD/MM/YYYY`), never US `MM/DD`.
- Recurring events = one row with an RRULE; expand only for the visible range.
- Secrets only in `.env` / Vercel env vars; never commit `.env`. Never log the iCloud app-specific password. (When multi-user arrives, passwords stored in the DB must be encrypted at rest.)
- Send the LLM only event titles and times, never notes (free tier data may be used by Google).
- The AI assistant never writes data directly: it calls tools; create/update/delete need a user confirm.

## Plan
Current phase plan: `docs/plan/phase-2.md` (Phases 0–1 done).

## Repo layout
```
/app            Next.js routes and UI
/components     shadcn/ui components
/lib            client utilities (parser, api client)
/api            FastAPI app (index.py is the Vercel entry)
/api/services   caldav_sync.py, parser_fallback.py, agent.py
/api/models     SQLAlchemy models
/scripts        one-off scripts (e.g. icloud_smoke_test.py)
/tests          pytest (backend) and vitest (frontend)
```

## How to work
- Plan briefly before coding; build in small steps and run each one before moving on.
- Write tests for the parser (60+ English phrases) and sync logic. Run `pytest` and `npm test` before saying a step is done.
- Prefer simple code over abstractions. No new dependency without a one-line reason.
- When a step needs something only the user can do (create an account, paste a password), stop and tell them exactly what to do.
- Check current Vercel docs for Python/FastAPI deployment rather than relying on memory.

## Commands
- Python setup (once): `py -3.12 -m venv .venv` then `.venv/Scripts/python -m pip install -r requirements-dev.txt` (run Python tools from `.venv`)
- Dev: run the backend and the frontend together; Next.js forwards `/api/*` to `:8000` in development
- Frontend dev: `npm run dev`
- Backend dev: `uvicorn api.index:app --reload --port 8000`
- DB migrate + owner row: `.venv/Scripts/python scripts/db_setup.py` (new migration: `.venv/Scripts/alembic revision --autogenerate -m "..."`, then check its Postgres SQL)
- Tests: `pytest` and `npm test`
- Deploy: `npx vercel deploy` (preview), `npx vercel deploy --prod`. Routing and region live in `vercel.json` (Vercel Services: `web` + `api`, region `sin1`). Preview URLs are protected: test them with `npx vercel curl <url>`.
