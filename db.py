"""
Where books live between visits.

Each signed-in user (one row per Google account) owns their books. A book
keeps everything needed to show it, fix a page or rebuild the PDF later:
the About Me answers, the style string, the uploaded photo, the character
reference, and one row per art slot (0 = cover, n = page n) with its picture,
text layout and status.

DATABASE_URL picks the database. Unset, it's a local SQLite file, which is
fine for testing; on Render it's a Postgres URL (Render Postgres, Neon, ...).

Events are a small audit log (sign-ins, books started and finished, page
failures, downloads) kept alongside the normal stdout logs, so what happened
to a given book can still be looked up after Render's log window rolls over.
"""

import os
from datetime import datetime, timezone

from sqlalchemy import (
    JSON,
    DateTime,
    ForeignKey,
    Integer,
    LargeBinary,
    String,
    Text,
    UniqueConstraint,
    create_engine,
    func,
    select,
)
from sqlalchemy.orm import DeclarativeBase, Mapped, Session, mapped_column, relationship, sessionmaker


def _database_url() -> str:
    url = os.environ.get("DATABASE_URL", "sqlite:///beanstalk.db")
    # Hosts hand out postgres:// URLs; SQLAlchemy wants the driver named.
    for prefix in ("postgres://", "postgresql://"):
        if url.startswith(prefix):
            return "postgresql+psycopg://" + url[len(prefix):]
    return url


DATABASE_URL = _database_url()
engine = create_engine(
    DATABASE_URL,
    # Free Postgres hosts drop idle connections; check before reuse.
    pool_pre_ping=True,
    connect_args={"check_same_thread": False} if DATABASE_URL.startswith("sqlite") else {},
)
SessionLocal = sessionmaker(engine, expire_on_commit=False)


def now() -> datetime:
    return datetime.now(timezone.utc)


class Base(DeclarativeBase):
    pass


class User(Base):
    __tablename__ = "users"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    google_sub: Mapped[str] = mapped_column(String(64), unique=True)  # Google's stable account id.
    email: Mapped[str] = mapped_column(String(320))
    name: Mapped[str] = mapped_column(String(200), default="")
    picture: Mapped[str] = mapped_column(Text, default="")
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=now)
    last_login: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=now)


class Book(Base):
    __tablename__ = "books"

    id: Mapped[str] = mapped_column(String(32), primary_key=True)
    user_id: Mapped[int] = mapped_column(ForeignKey("users.id"), index=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=now)
    # "generating" while the pictures are being drawn, then "ready", or
    # "failed" if the character reference couldn't be drawn at all.
    status: Mapped[str] = mapped_column(String(16), default="generating")
    error: Mapped[str] = mapped_column(Text, default="")
    about: Mapped[dict] = mapped_column(JSON)
    style_label: Mapped[str] = mapped_column(String(64))
    style_text: Mapped[str] = mapped_column(Text)
    outfit: Mapped[str] = mapped_column(Text, default="")
    accessory: Mapped[str] = mapped_column(Text, default="")
    photo: Mapped[bytes] = mapped_column(LargeBinary)
    reference_mime: Mapped[str] = mapped_column(String(32), default="")
    reference_data: Mapped[bytes | None] = mapped_column(LargeBinary, nullable=True)
    # Status of the reference step, shown as the first row of the progress list.
    reference_status: Mapped[str] = mapped_column(String(16), default="pending")

    pages: Mapped[list["PageArt"]] = relationship(
        back_populates="book", order_by="PageArt.number", cascade="all, delete-orphan"
    )


class PageArt(Base):
    """One art slot of a book: 0 is the cover, n is story page n."""

    __tablename__ = "pages"
    __table_args__ = (UniqueConstraint("book_id", "number"),)

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    book_id: Mapped[str] = mapped_column(ForeignKey("books.id", ondelete="CASCADE"), index=True)
    number: Mapped[int] = mapped_column(Integer)
    # pending -> drawing -> checking -> done | error
    status: Mapped[str] = mapped_column(String(16), default="pending")
    mime: Mapped[str] = mapped_column(String(32), default="")
    data: Mapped[bytes | None] = mapped_column(LargeBinary, nullable=True)
    layout: Mapped[dict | None] = mapped_column(JSON, nullable=True)
    warnings: Mapped[list] = mapped_column(JSON, default=list)
    error: Mapped[str] = mapped_column(Text, default="")
    started_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    finished_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)

    book: Mapped[Book] = relationship(back_populates="pages")


class Event(Base):
    __tablename__ = "events"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=now, index=True)
    user_id: Mapped[int | None] = mapped_column(Integer, nullable=True)
    book_id: Mapped[str | None] = mapped_column(String(32), nullable=True)
    kind: Mapped[str] = mapped_column(String(32))
    detail: Mapped[str] = mapped_column(Text, default="")


def init() -> None:
    Base.metadata.create_all(engine)


def session() -> Session:
    return SessionLocal()


def record(kind: str, *, user_id: int | None = None, book_id: str | None = None, detail: str = "") -> None:
    """Add one line to the events table. Never lets a logging failure break
    the request that triggered it."""
    try:
        with session() as s:
            s.add(Event(kind=kind, user_id=user_id, book_id=book_id, detail=detail[:2000]))
            s.commit()
    except Exception:
        import logging

        logging.getLogger("beanstalk").exception("Couldn't write event %s", kind)


def books_started_since(user_id: int, since: datetime) -> int:
    with session() as s:
        return s.scalar(
            select(func.count()).select_from(Book).where(Book.user_id == user_id, Book.created_at >= since)
        ) or 0
