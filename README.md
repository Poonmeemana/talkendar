# Talkendar

## The Problem & Solution

**The Problem:** Adding one event in iPhone Calendar takes a dozen taps: open the app, tap +, type a title, open the date picker, scroll to the day, scroll the hour and minute wheels, pick a calendar, save. Repeating events and to-dos take even more. And when you want to know "what does December look like?" or "which days am I free next week?", the only way is to scroll through the calendar and work it out yourself.

**The Solution:** **Talkendar** is a web calendar you type into. One short English sentence such as `dentist tmr 2pm`, `gym every Mon Wed 7am` or `pay rent by Fri !high` becomes an event or task as you type, and Enter saves it. **Everything syncs both ways with iPhone Calendar through iCloud.** The same box answers questions about your calendar, like `summary of December` or `which days are free next week?`, and it can prepare changes, like `move my dentist to 4pm`, that are only saved when you tap Confirm. It runs on free tiers only, at $0 a month.

---

## Key Features

- **One-sentence quick add.** Dates, times, repeats (`every Mon Wed`), deadlines (`by Fri`) and priority (`!high`) are read as you type. A live preview shows how the sentence was understood. Dates are day first (`23/12`), times are 24-hour.
- **Two-way iPhone sync** through iCloud CalDAV. New events and edits reach iPhone Calendar as you save them, and iPhone changes come back when the app opens and every 2 minutes while it's open. Events keep their iPhone calendar colors.
- **Ask the calendar** Talkendar tells a question from a new event using simple rules (`summary of December` is a question, `do laundry sat` is an event), and you can switch it either way with one tap.
- **Answers built on real calendar data.** A Gemini model calls calendar tools (list, search, free days, free time slots, summary) that do the counting. It sees event titles and times only, never notes.

---

## Preview

Phone screenshots of a demo calendar filled with made-up events. The answers are from the real Gemini model.

<table>
  <tr>
    <td>
      <b>Quick add with live preview</b><br/>
      <img src="images/talkendar/01-quick-add.png" width="360" alt="Typing 'call with Ann tmr 9:15' shows a preview card: Thu 10 Dec, 09:15–10:15, a warning that it overlaps Standup, and a choice of three calendars" />
    </td>
  </tr>
  <tr>
    <td>
      <b>Ask instead of add</b><br/>
      <img src="images/talkendar/03-ask-card.png" width="360" alt="Typing 'summary of December' switches the preview to an Ask Talkendar card showing 20 questions left today, with Ask and 'Add as event instead'" />
    </td>
  </tr>
  <tr>
    <td>
      <b>Summary of a month</b><br/>
      <img src="images/talkendar/04-summary-answer.png" width="360" alt="Answer to 'summary of December': 39 events across 21 busy days plus 2 tasks, the most frequent events, and the all-day events" />
    </td>
  </tr>
  <tr>
    <td>
      <b>Free days</b><br/>
      <img src="images/talkendar/05-free-days.png" width="360" alt="Answer to 'which days are free next week?': Sat 19 Dec and Sun 20 Dec" />
    </td>
  </tr>
  <tr>
    <td>
      <b>A change waiting for Confirm</b><br/>
      <img src="images/talkendar/06-change-card.png" width="360" alt="Answer to 'move my dentist to 4pm': an event chip for Dentist and a card to move it from 14:00–15:00 to 16:00–17:00 on Fri 11 Dec, with Cancel and Confirm" />
    </td>
  </tr>
</table>

---

## Feature details

- **Quick add.** A live preview shows how the sentence was read: title, day and time, repeat rule, and which calendar it goes to. Press Enter to save; a "Saved" message offers Undo for 10 seconds.
- **Overlap warning.** The preview warns when a new event overlaps an existing one.
- **Calendars in their iPhone colors.** The last calendar you pick becomes the default.
- **Next 7 days.** A strip with a dot on busy days; tap a day to show only that day.
- **Month view** as a second screen.
- **Two-way iCloud sync.** New events are pushed to iCloud as you save them. Changes made on the iPhone are pulled in when the app opens, when you return to it, and every 2 minutes while it's open.

### Asking the calendar

The same box answers questions. The preview switches to **Ask Talkendar** when the sentence reads as a question, and you can switch it either way with "Ask instead" / "Add as event instead". A sentence is a question when it:

1. ends with `?`;
2. starts with what, which, when, where, who, how, is, are or can;
3. starts with summary or summarize;
4. starts with reschedule, delete, cancel or rename;
5. starts with do, show, find or list followed by I, we, you, me or my (`do I have anything tomorrow`);
6. starts with change or move followed by the title of an upcoming event (`change dentist to 4pm`; but `change oil sat` is a new event);
7. starts with do, show, find or list and has no date or time (`do laundry sat` is an event).

Everything else is a new event or task.

- **Answers** come from a Gemini model (free tier) that calls calendar tools: list events, search by title, free days, free time slots, and a summary of a period. The tools compute the facts; the model only words the answer.

## Stack

| Part | Choice |
|---|---|
| Frontend | Next.js (App Router, TypeScript), Tailwind, shadcn/ui, TanStack Query |
| Sentence parsing | `chrono-node` (English, DD/MM) plus custom rules for repeats and tasks |
| Backend | FastAPI (Python 3.12) as Vercel Python functions under `/api` |
| Database | PostgreSQL on Neon, SQLAlchemy 2, Alembic |
| iPhone sync | iCloud CalDAV with `caldav` and `icalendar` |
| Assistant | Gemini API free tier (`gemini-3.5-flash-lite`), `generateContent` with function calling over plain HTTPS (no SDK) |
| Hosting | Vercel Hobby |

It is built to run at $0 a month: no always-on server, no background workers, and every request finishes in under 10 seconds.

## Run it locally

You need Node.js, Python 3.12, a Neon database, an iCloud app-specific password (create one at appleid.apple.com → Sign-In and Security → App-Specific Passwords), and a free Gemini API key from Google AI Studio (aistudio.google.com → Get API key; no card needed).

```bash
# 1. Install
npm install
py -3.12 -m venv .venv
.venv/Scripts/python -m pip install -r requirements-dev.txt

# 2. Configure: copy the example and fill it in (see below)
cp .env.example .env

# 3. Create the database tables and the owner row (safe to run again)
.venv/Scripts/python scripts/db_setup.py

# 4. Start the backend and the frontend, in two terminals
.venv/Scripts/python -m uvicorn api.index:app --reload --port 8000
npm run dev
```

Open http://localhost:3000 and log in with your `APP_PASSWORD`. In development, Next.js forwards `/api/*` to the backend on port 8000.

Your local copy talks to the same database and iCloud account as production, so events you add locally really appear on your iPhone.

### Environment variables

| Name | What it is |
|---|---|
| `APP_PASSWORD` | The login password. At least 12 characters; a long passphrase is best. |
| `SESSION_SECRET` | Signs the login cookie. At least 32 random characters, different from the password. Generate one with `.venv/Scripts/python -c "import secrets; print(secrets.token_urlsafe(48))"` |
| `DATABASE_URL` | Neon direct connection string, used for migrations |
| `DATABASE_URL_POOLED` | Neon pooled connection string, used by the app |
| `ICLOUD_USERNAME` | Your Apple ID email |
| `ICLOUD_APP_PASSWORD` | iCloud app-specific password |
| `OWNER_USER_ID` | Optional. Owner id for single-user mode; defaults to `00000000-0000-0000-0000-000000000001` |
| `TIMEZONE` | Optional. Defaults to `Asia/Bangkok` |
| `GEMINI_API_KEY` | Gemini API key for the assistant (free tier) |
| `GEMINI_MODEL` | Optional. Defaults to `gemini-3.5-flash-lite` |

Keep secrets in `.env` (never committed) and in Vercel's environment variables. Never put them in code.

## Tests

```bash
.venv/Scripts/python -m pytest   # backend: API, login, sync (fake iCloud), assistant (scripted fake model)
npm test                         # frontend: sentence parser (60+ phrases), ask-or-add rules, calendar helpers
```

Tests never contact iCloud or Google. To try the real model without sending your calendar, `scripts/assistant_fake_check.py "question"` asks Gemini about fake events in a throwaway database; `scripts/gemini_smoke_test.py` checks the key with one fake tool call.

## Deploy

The site runs on Vercel as two services, `web` (Next.js) and `api` (FastAPI), in the `sin1` region; see `vercel.json`.

```bash
npx vercel deploy          # preview (protected by Vercel login; test with: npx vercel curl <url>)
npx vercel deploy --prod   # production
```

Production needs `APP_PASSWORD`, `SESSION_SECRET`, `DATABASE_URL_POOLED`, `ICLOUD_USERNAME`, `ICLOUD_APP_PASSWORD` and `GEMINI_API_KEY` set for the Production environment. Run `scripts/db_setup.py` from your machine after adding a migration.

On the iPhone: open the site in Safari, then Share → Add to Home Screen.

## Project layout

```
app/          Next.js pages: home (quick add), /month, /login
components/   UI pieces (quick add, assistant, week strip, list, edit dialog, month grid) and shadcn/ui
hooks/        TanStack Query data hooks
lib/          parser.ts (sentence parser), ask.ts (ask-or-add rules), calendar.ts (date helpers), api client
proxy.ts      Sends logged-out visitors to /login
api/          FastAPI app; index.py is the Vercel entry point
api/routes/   events, calendars, sync, chat
api/services/ auth, events, caldav_sync, gemini (HTTPS client), agent (assistant loop), agent_tools (calendar tools)
api/models/   SQLAlchemy models
alembic/      Database migrations
scripts/      db_setup.py, iCloud checks, Gemini checks
tests/        pytest and vitest tests
docs/plan/    Phase plans and results
```

## Known limits

- Single user for now; every table has a `user_id` so more users can be added later.
- English input only.
- From Talkendar, a repeating event can be renamed or deleted but not moved to a new time.
- If you delete or move one occurrence of a repeating event on the iPhone, Talkendar shows that event read-only and still shows the deleted occurrence.
- Tasks can't be marked done yet, only deleted.
- Quick add has no AI fallback yet: a sentence the parser can't read needs rewording ("Read with AI" is planned).
- An event already synced to iCloud can't be moved to another calendar.
