"""SQLAlchemy models. Every table except `users` has a non-null user_id (multi-user later)."""
import secrets
import uuid
from datetime import date, datetime

from sqlalchemy import (
    Boolean, CheckConstraint, Date, DateTime, ForeignKey, Index, Integer, MetaData, String, Text, UniqueConstraint, Uuid, false,
    func,
)
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column

# Stable constraint names, so Alembic migrations are predictable on every database.
NAMING = {
    "ix": "ix_%(column_0_label)s",
    "uq": "uq_%(table_name)s_%(column_0_name)s",
    "ck": "ck_%(table_name)s_%(constraint_name)s",
    "fk": "fk_%(table_name)s_%(column_0_name)s_%(referred_table_name)s",
    "pk": "pk_%(table_name)s",
}


class Base(DeclarativeBase):
    metadata = MetaData(naming_convention=NAMING)


class Timestamps:
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now(), onupdate=func.now())


class User(Timestamps, Base):
    __tablename__ = "users"

    id: Mapped[uuid.UUID] = mapped_column(Uuid, primary_key=True, default=uuid.uuid4)
    email: Mapped[str | None] = mapped_column(String(320), unique=True)
    timezone: Mapped[str] = mapped_column(String(64), default="Asia/Bangkok", server_default="Asia/Bangkok")

    # Login: random key mixed into every cookie signature; replacing it logs out all devices.
    session_key: Mapped[str] = mapped_column(String(64), default=lambda: secrets.token_hex(32))
    failed_logins: Mapped[int] = mapped_column(Integer, default=0, server_default="0")
    locked_until: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))

    # Assistant: questions asked on ask_day (owner's local day); capped per day.
    ask_day: Mapped[date | None] = mapped_column(Date)
    ask_count: Mapped[int] = mapped_column(Integer, default=0, server_default="0")


class Calendar(Timestamps, Base):
    """An iCloud calendar (or a local one before it is linked)."""
    __tablename__ = "calendars"
    __table_args__ = (UniqueConstraint("user_id", "icloud_url", name="user_icloud_url"),)

    id: Mapped[uuid.UUID] = mapped_column(Uuid, primary_key=True, default=uuid.uuid4)
    user_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"), index=True)
    name: Mapped[str] = mapped_column(String(200))
    color: Mapped[str | None] = mapped_column(String(16))
    icloud_url: Mapped[str | None] = mapped_column(Text)
    sync_token: Mapped[str | None] = mapped_column(Text)  # CalDAV sync-token / ctag from the last pull
    is_default: Mapped[bool] = mapped_column(Boolean, default=False, server_default=false())


class Event(Timestamps, Base):
    """Events and tasks. Timed events use start_at/end_at (UTC); all-day events use local dates
    (end exclusive). Tasks have no start, only an optional due_at or due_date. A recurring event
    is one row with an RRULE, expanded in `timezone` for the visible range only."""
    __tablename__ = "events"
    __table_args__ = (
        CheckConstraint("kind IN ('event', 'task')", name="kind"),
        CheckConstraint("priority IS NULL OR priority IN ('high', 'medium', 'low')", name="priority"),
        CheckConstraint(
            "(kind = 'task' AND start_at IS NULL AND end_at IS NULL AND start_date IS NULL AND end_date IS NULL)"
            " OR (kind = 'event' AND all_day AND start_date IS NOT NULL AND end_date IS NOT NULL"
            " AND start_at IS NULL AND end_at IS NULL)"
            " OR (kind = 'event' AND NOT all_day AND start_at IS NOT NULL AND end_at IS NOT NULL"
            " AND start_date IS NULL AND end_date IS NULL)",
            name="shape",
        ),
        UniqueConstraint("user_id", "icloud_uid", name="user_icloud_uid"),
        Index("ix_events_user_start_at", "user_id", "start_at"),
        Index("ix_events_user_start_date", "user_id", "start_date"),
    )

    id: Mapped[uuid.UUID] = mapped_column(Uuid, primary_key=True, default=uuid.uuid4)
    user_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"))
    calendar_id: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("calendars.id", ondelete="SET NULL"))
    kind: Mapped[str] = mapped_column(String(8), default="event")
    title: Mapped[str] = mapped_column(Text)
    notes: Mapped[str | None] = mapped_column(Text)  # never sent to the LLM

    all_day: Mapped[bool] = mapped_column(Boolean, default=False, server_default=false())
    start_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    end_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    start_date: Mapped[date | None] = mapped_column(Date)
    end_date: Mapped[date | None] = mapped_column(Date)
    timezone: Mapped[str] = mapped_column(String(64), default="Asia/Bangkok", server_default="Asia/Bangkok")
    rrule: Mapped[str | None] = mapped_column(Text)

    due_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    due_date: Mapped[date | None] = mapped_column(Date)
    priority: Mapped[str | None] = mapped_column(String(8))
    completed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))

    # iCloud CalDAV identity and change tracking
    icloud_uid: Mapped[str | None] = mapped_column(Text)
    icloud_href: Mapped[str | None] = mapped_column(Text)
    icloud_etag: Mapped[str | None] = mapped_column(Text)
    deleted_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))  # soft delete until pushed
    needs_push: Mapped[bool] = mapped_column(Boolean, default=False, server_default=false())  # local change not in iCloud yet
    push_error: Mapped[str | None] = mapped_column(Text)  # last push problem, shown in the UI
    edit_blocked: Mapped[str | None] = mapped_column(Text)  # why Talkendar must not rewrite it (e.g. iPhone exceptions)
