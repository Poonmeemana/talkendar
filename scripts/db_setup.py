"""Create/upgrade the database schema and the owner row. Safe to run again.

Usage: .venv/Scripts/python scripts/db_setup.py
Never prints DATABASE_URL (it contains the password).
"""
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from alembic import command  # noqa: E402
from alembic.config import Config  # noqa: E402
from sqlalchemy import func, inspect, select  # noqa: E402
from sqlalchemy.engine import make_url  # noqa: E402
from sqlalchemy.orm import Session  # noqa: E402

from api.db import database_url, make_engine  # noqa: E402
from api.models import Event, User  # noqa: E402
from api.services.owner import ensure_owner  # noqa: E402


def main() -> None:
    url = make_url(database_url())
    print(f"Database: {url.drivername} on {url.host}")
    if url.host and "neon.tech" in url.host and "-pooler" not in url.host:
        print("  note: this is Neon's direct host; for the app, prefer the pooled one (host contains '-pooler').")

    cfg = Config(str(ROOT / "alembic.ini"))
    cfg.set_main_option("script_location", str(ROOT / "alembic"))
    command.upgrade(cfg, "head")

    engine = make_engine()
    print("Tables:", ", ".join(sorted(t for t in inspect(engine).get_table_names() if t != "alembic_version")))
    with Session(engine) as s:
        owner = ensure_owner(s)
        s.commit()
        events = s.scalar(select(func.count()).select_from(Event).where(Event.user_id == owner.id))
        users = s.scalar(select(func.count()).select_from(User))
    print(f"Owner: {owner.id} (timezone {owner.timezone}); users={users}, owner events={events}")
    print("OK")


if __name__ == "__main__":
    main()
