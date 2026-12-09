"""Database engine and sessions. DATABASE_URL comes from .env locally and from Vercel env vars."""
import os
from collections.abc import Iterator

from dotenv import load_dotenv
from sqlalchemy import Engine, create_engine
from sqlalchemy.orm import Session, sessionmaker
from sqlalchemy.pool import NullPool

load_dotenv()


def database_url(raw: str | None = None) -> str:
    url = (raw if raw is not None else os.environ.get("DATABASE_URL", "")).strip()
    if not url:
        raise RuntimeError("DATABASE_URL is not set (see .env.example)")
    for prefix in ("postgresql://", "postgres://"):
        if url.startswith(prefix):
            return "postgresql+psycopg://" + url[len(prefix):]
    return url


def app_database_url() -> str:
    """The app uses Neon's pooled host when given; migrations use DATABASE_URL (direct)."""
    return database_url(os.environ.get("DATABASE_URL_POOLED") or None)


def make_engine(raw: str | None = None) -> Engine:
    url = database_url(raw)
    if url.startswith("postgresql"):
        # Serverless: no pool kept between requests; use Neon's pooled ("-pooler") host instead.
        return create_engine(url, poolclass=NullPool)
    return create_engine(url)


_sessionmaker: sessionmaker[Session] | None = None


def get_session() -> Iterator[Session]:
    """FastAPI dependency: one session per request."""
    global _sessionmaker
    if _sessionmaker is None:
        _sessionmaker = sessionmaker(make_engine(app_database_url()), expire_on_commit=False)
    with _sessionmaker() as session:
        yield session
