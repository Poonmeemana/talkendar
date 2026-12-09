"""Ask the real Gemini model questions about FAKE events in a throwaway in-memory database.
Nothing from the real calendar is sent. Usage: .venv/Scripts/python scripts/assistant_fake_check.py "question" ...
"""
import sys
import time
import uuid
from datetime import date, datetime, timedelta, timezone
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import api.db  # noqa: E402,F401  (loads .env)
from sqlalchemy import create_engine, func, select  # noqa: E402
from sqlalchemy.orm import sessionmaker  # noqa: E402
from sqlalchemy.pool import StaticPool  # noqa: E402

from api.models import Base, Calendar, Event, User  # noqa: E402
from api.services import agent, gemini  # noqa: E402

sys.stdout.reconfigure(encoding="utf-8")
UTC = timezone.utc
NOW = datetime(2026, 12, 9, 3, tzinfo=UTC)  # Wed 9 Dec 10:00 Bangkok


def bkk(d, h, m=0):
    return datetime(2026, 12, d, h, m, tzinfo=UTC) - timedelta(hours=7)


def fake_db():
    eng = create_engine("sqlite://", poolclass=StaticPool, connect_args={"check_same_thread": False})
    Base.metadata.create_all(eng)
    S = sessionmaker(eng, expire_on_commit=False)
    uid = uuid.uuid4()
    with S() as s:
        s.add(User(id=uid, timezone="Asia/Bangkok"))
        work, home = Calendar(user_id=uid, name="Work"), Calendar(user_id=uid, name="Home", is_default=True)
        s.add_all([work, home])
        s.flush()
        for t, d, (h, m), (h2, m2), c in [("Standup", 10, (9, 0), (9, 30), work), ("Dentist", 11, (14, 0), (15, 0), home),
                                          ("Team lunch", 14, (12, 0), (13, 0), work), ("Gym", 15, (7, 0), (8, 0), home),
                                          ("Board review", 17, (10, 0), (12, 0), work)]:
            s.add(Event(user_id=uid, kind="event", title=t, notes="SECRET-NOTE", all_day=False, calendar_id=c.id,
                        timezone="Asia/Bangkok", start_at=bkk(d, h, m), end_at=bkk(d, h2, m2)))
        s.add(Event(user_id=uid, kind="event", title="Mum's birthday", all_day=True, start_date=date(2026, 12, 12),
                    end_date=date(2026, 12, 13), calendar_id=home.id, timezone="Asia/Bangkok"))
        s.commit()
    return S, uid


def main(questions):
    S, uid = fake_db()
    sent = []

    def spy(contents, system, decls, timeout):
        sent.append(str(contents))
        return gemini.call(contents, system, decls, timeout)

    with S() as s:
        before = s.scalar(select(func.count()).select_from(Event))
    for q in questions:
        with S() as s:
            t0 = time.perf_counter()
            try:
                out = agent.chat(s, uid, [{"role": "user", "text": q}], spy, now=NOW)
            except gemini.GeminiError as e:
                print(f"\nQ: {q}\n   {time.perf_counter() - t0:.1f}s ERROR {e.kind}")
                continue
            s.rollback()
        print(f"\nQ: {q}\n   {time.perf_counter() - t0:.1f}s, tools={out['used_tools']}\nA: {out['reply']}")
        for p in out["proposals"]:
            print(f"   card {p['id']}: [{p['action']}] {p['summary']}")
    with S() as s:
        after = s.scalar(select(func.count()).select_from(Event))
    print(f"\nnotes ever sent: {any('SECRET-NOTE' in x for x in sent)}; events before/after: {before}/{after}")


if __name__ == "__main__":
    main(sys.argv[1:] or ["move my dentist to 4pm", "add lunch with Ann tomorrow at 12:30",
                          "delete the gym session", "cancel all my work meetings next week"])
