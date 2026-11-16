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
    Boolean,
    DateTime,
    Float,
    ForeignKey,
    Integer,
    LargeBinary,
    String,
    Text,
    UniqueConstraint,
    create_engine,
    func,
    inspect,
    select,
    text,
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
    # Which story (stories.STORIES key) and the hero's pronouns.
    story: Mapped[str | None] = mapped_column(String(16), nullable=True)
    pronoun: Mapped[str | None] = mapped_column(String(8), nullable=True)
    # Where the whole book is: hero, pages, checking, layout, binding, done.
    stage: Mapped[str | None] = mapped_column(String(16), nullable=True)
    # The finished PDF, built once when the book is done and kept, so it
    # downloads instantly on any later visit.
    pdf: Mapped[bytes | None] = mapped_column(LargeBinary, nullable=True)
    finished_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)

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
    # Quality loop: how many times this picture was generated (max 3), the
    # chosen attempt's check score, and what the check found on it.
    attempts: Mapped[int | None] = mapped_column(Integer, nullable=True)
    chosen_attempt: Mapped[int | None] = mapped_column(Integer, nullable=True)
    score: Mapped[int | None] = mapped_column(Integer, nullable=True)
    analysis: Mapped[dict | None] = mapped_column(JSON, nullable=True)
    thumb: Mapped[bytes | None] = mapped_column(LargeBinary, nullable=True)

    book: Mapped[Book] = relationship(back_populates="pages")


class Character(Base):
    """The character bible: one stored picture per character per story,
    drawn once by pregen.py. The words are in stories.py."""

    __tablename__ = "characters"
    __table_args__ = (UniqueConstraint("story", "key"),)

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    story: Mapped[str] = mapped_column(String(16))
    key: Mapped[str] = mapped_column(String(32))
    name: Mapped[str] = mapped_column(String(64))
    description: Mapped[str] = mapped_column(Text)
    image: Mapped[bytes] = mapped_column(LargeBinary)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=now)


class Scene(Base):
    """A page drawn ahead of time with the hero stand-in, by pregen.py.
    Every book edits its own child into these."""

    __tablename__ = "scenes"
    __table_args__ = (UniqueConstraint("story", "number"),)

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    story: Mapped[str] = mapped_column(String(16))
    number: Mapped[int] = mapped_column(Integer)
    image: Mapped[bytes] = mapped_column(LargeBinary)
    analysis: Mapped[dict | None] = mapped_column(JSON, nullable=True)
    attempts: Mapped[int] = mapped_column(Integer, default=1)
    score: Mapped[int] = mapped_column(Integer, default=0)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=now)


class Event(Base):
    __tablename__ = "events"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=now, index=True)
    user_id: Mapped[int | None] = mapped_column(Integer, nullable=True)
    book_id: Mapped[str | None] = mapped_column(String(32), nullable=True)
    kind: Mapped[str] = mapped_column(String(32))
    detail: Mapped[str] = mapped_column(Text, default="")


class Transaction(Base):
    """One line of a user's account: money in (positive cents) or out
    (negative). The balance is the sum of the lines that count (see
    balance_cents). What caused each line is kept in kind/description and the
    book or Stripe object it points at."""

    __tablename__ = "transactions"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    user_id: Mapped[int] = mapped_column(ForeignKey("users.id"), index=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=now)
    # deposit      Stripe Checkout payment (pending until Stripe says paid)
    # book         $0.99 charged for a generated book
    # book_refund  that $0.99 credited back (book failed, or refund asked for)
    # refund       money sent back to the card through Stripe
    # print        a printed copy ordered (book + shipping + tax)
    # print_refund that charge credited back (Lulu refused it, or canceled)
    kind: Mapped[str] = mapped_column(String(16))
    amount_cents: Mapped[int] = mapped_column(Integer)
    # pending -> completed | failed. Refunds: requested -> completed | failed.
    status: Mapped[str] = mapped_column(String(16), default="completed")
    description: Mapped[str] = mapped_column(Text, default="")
    book_id: Mapped[str | None] = mapped_column(String(32), nullable=True)
    stripe_id: Mapped[str | None] = mapped_column(String(255), nullable=True, unique=True)
    payment_intent: Mapped[str | None] = mapped_column(String(255), nullable=True)
    # A refund points at the deposit it returns.
    refund_of: Mapped[int | None] = mapped_column(ForeignKey("transactions.id"), nullable=True)
    processed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)


# Lines that count toward the balance. A requested refund holds its money
# straight away, so it can't be spent while Stripe processes it.
COUNTED = ("completed", "requested")


def balance_cents(s: Session, user_id: int) -> int:
    return s.scalar(
        select(func.coalesce(func.sum(Transaction.amount_cents), 0)).where(
            Transaction.user_id == user_id, Transaction.status.in_(COUNTED)
        )
    ) or 0


class PrintOrder(Base):
    """A printed copy of a book, ordered through Lulu's print API (sandbox).

    approved   the person paged through the PDF and approved it for print
    quoted     address entered, Lulu priced printing + shipping
    placed     paid from the balance, print files made, Lulu job created
    failed     Lulu refused the job (the charge is refunded)
    canceled   canceled before production (the charge is refunded)
    """

    __tablename__ = "print_orders"

    id: Mapped[str] = mapped_column(String(32), primary_key=True)
    user_id: Mapped[int] = mapped_column(ForeignKey("users.id"), index=True)
    book_id: Mapped[str] = mapped_column(ForeignKey("books.id", ondelete="CASCADE"), index=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=now)
    approved_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    placed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    status: Mapped[str] = mapped_column(String(16), default="approved")
    address: Mapped[dict | None] = mapped_column(JSON, nullable=True)
    shipping_level: Mapped[str] = mapped_column(String(16), default="MAIL")
    # Lulu's cost calculation, and what we charge (book + shipping + tax).
    quote: Mapped[dict | None] = mapped_column(JSON, nullable=True)
    price_cents: Mapped[int | None] = mapped_column(Integer, nullable=True)
    page_count: Mapped[int | None] = mapped_column(Integer, nullable=True)
    # Lulu downloads the print files from us by this unguessable token.
    token: Mapped[str] = mapped_column(String(64), unique=True)
    interior: Mapped[bytes | None] = mapped_column(LargeBinary, nullable=True)
    cover: Mapped[bytes | None] = mapped_column(LargeBinary, nullable=True)
    lulu_id: Mapped[str | None] = mapped_column(String(32), nullable=True)
    lulu_status: Mapped[str] = mapped_column(String(32), default="")
    lulu_message: Mapped[str] = mapped_column(Text, default="")
    tracking: Mapped[list | None] = mapped_column(JSON, nullable=True)
    error: Mapped[str] = mapped_column(Text, default="")


class ApiCall(Base):
    """One call to Gemini and what it cost, so the cost of a book can be
    compared with the $0.99 charged for it."""

    __tablename__ = "api_calls"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=now, index=True)
    user_id: Mapped[int | None] = mapped_column(Integer, nullable=True)
    book_id: Mapped[str | None] = mapped_column(String(32), nullable=True, index=True)
    page: Mapped[int | None] = mapped_column(Integer, nullable=True)
    # reference, page, analysis, edit, scene (pre-generation), bible, ...
    purpose: Mapped[str] = mapped_column(String(32))
    attempt: Mapped[int] = mapped_column(Integer, default=1)
    model: Mapped[str] = mapped_column(String(64))
    input_tokens: Mapped[int] = mapped_column(Integer, default=0)
    output_tokens: Mapped[int] = mapped_column(Integer, default=0)
    images: Mapped[int] = mapped_column(Integer, default=0)
    # Of output_tokens, how many were picture (the rest bill at the text rate).
    image_tokens: Mapped[int | None] = mapped_column(Integer, nullable=True)
    cost_usd: Mapped[float] = mapped_column(Float, default=0.0)
    ms: Mapped[int] = mapped_column(Integer, default=0)
    ok: Mapped[bool] = mapped_column(Boolean, default=True)
    fake: Mapped[bool] = mapped_column(Boolean, default=False)
    error: Mapped[str] = mapped_column(Text, default="")


def init() -> None:
    Base.metadata.create_all(engine)
    _add_missing_columns()


def _add_missing_columns() -> None:
    """create_all() makes new tables but never changes existing ones. Add
    any column the models have and the database lacks (always nullable), so
    a deploy with new columns doesn't need a manual migration."""
    existing = inspect(engine)
    with engine.begin() as conn:
        for table in Base.metadata.sorted_tables:
            if not existing.has_table(table.name):
                continue
            have = {c["name"] for c in existing.get_columns(table.name)}
            for column in table.columns:
                if column.name not in have:
                    kind = column.type.compile(dialect=engine.dialect)
                    conn.execute(text(f'ALTER TABLE {table.name} ADD COLUMN "{column.name}" {kind}'))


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


def record_call(fields: dict) -> None:
    """imagegen.CALL_LOG: store one Gemini call and its estimated cost."""
    import pricing

    cost = pricing.cost(fields.get("model", ""), fields.get("input_tokens", 0),
                        fields.get("output_tokens", 0), fields.get("images", 0), fields.get("image_tokens"))
    try:
        with session() as s:
            s.add(ApiCall(
                user_id=fields.get("user_id"), book_id=fields.get("book_id"), page=fields.get("page"),
                purpose=fields.get("purpose", "other") + ("+transport-retry" if fields.get("transport_retry") else ""),
                attempt=fields.get("attempt", 1), model=fields.get("model", ""),
                input_tokens=fields.get("input_tokens", 0), output_tokens=fields.get("output_tokens", 0),
                images=fields.get("images", 0), image_tokens=fields.get("image_tokens"), cost_usd=cost, ms=fields.get("ms", 0),
                ok=fields.get("ok", True), fake=fields.get("fake", False), error=fields.get("error", ""),
            ))
            s.commit()
    except Exception:
        import logging

        logging.getLogger("beanstalk").exception("Couldn't record an API call")
