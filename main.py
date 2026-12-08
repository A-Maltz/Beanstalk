import asyncio
import logging
import os
import secrets
import time
import uuid
from zoneinfo import ZoneInfo
from datetime import timedelta
from io import BytesIO
from urllib.parse import quote

from dotenv import load_dotenv

load_dotenv()

from authlib.integrations.starlette_client import OAuth, OAuthError
from contextlib import asynccontextmanager
from fastapi import FastAPI, Form, HTTPException, Request, UploadFile
from fastapi.responses import HTMLResponse, JSONResponse, RedirectResponse, Response
from fastapi.staticfiles import StaticFiles
from sqlalchemy import func, select
from starlette.middleware.sessions import SessionMiddleware

import db
import imagegen
import book
import checks
import pipeline
import pricing
import printing
import template
import ui
import wallet
from stories import DEFAULT_STORY, PRONOUNS, STORIES, STYLE

# ---------- Logging ----------
#
# Everything goes to stdout, which Render keeps in the service's Logs tab.
# Notable events (sign-ins, books, failures, downloads) are also written to
# the events table by db.record(), so they outlast Render's log window.

logging.basicConfig(
    level=os.environ.get("LOG_LEVEL", "INFO"),
    format="%(asctime)s %(levelname)-7s %(name)s: %(message)s",
)
log = logging.getLogger("beanstalk")
# The status endpoint is polled every couple of seconds; uvicorn's own access
# log would repeat every poll. Our middleware logs requests instead.
logging.getLogger("uvicorn.access").setLevel(logging.WARNING)


@asynccontextmanager
async def lifespan(_app: FastAPI):
    db.init()
    imagegen.CALL_LOG = db.record_call
    for book_id, numbers in pipeline.recover().items():
        _spawn(pipeline.resume(book_id, numbers))
    log.info("Started: database=%s fake_images=%s", db.DATABASE_URL.split("://")[0], imagegen.FAKE_IMAGES)
    yield


app = FastAPI(lifespan=lifespan)
app.mount("/static", StaticFiles(directory="static"), name="static")
app.include_router(wallet.router)
app.include_router(printing.router)
templates = ui.templates

# ---------- Sign in with Google ----------
#
# Only signed-in users can make books (each book costs real Gemini money) and
# each user only ever sees their own books. The session cookie holds just the
# user's id, signed with SESSION_SECRET.
#
# Google credentials come from GOOGLE_CLIENT_ID / GOOGLE_CLIENT_SECRET. The
# redirect URI registered with Google must be <PUBLIC_URL>/auth/callback.
# DEV_LOGIN=1 (local .env only, never on Render) adds a no-Google "test user"
# button so the app can be clicked through before credentials exist.

GOOGLE_CLIENT_ID = os.environ.get("GOOGLE_CLIENT_ID", "")
GOOGLE_CLIENT_SECRET = os.environ.get("GOOGLE_CLIENT_SECRET", "")
PUBLIC_URL = ui.public_url()
DEV_LOGIN = os.environ.get("DEV_LOGIN") == "1"
SESSION_SECRET = os.environ.get("SESSION_SECRET") or secrets.token_hex(32)
SESSION_DAYS = 30
OPEN_PATHS = ("/login", "/auth/", "/static/", "/healthz", "/privacy", "/print-files/")

if not os.environ.get("SESSION_SECRET"):
    log.warning("SESSION_SECRET is not set: everyone is signed out whenever the server restarts.")
if not GOOGLE_CLIENT_ID:
    log.warning("GOOGLE_CLIENT_ID is not set: Google sign-in is off.")

oauth = OAuth()
oauth.register(
    name="google",
    client_id=GOOGLE_CLIENT_ID,
    client_secret=GOOGLE_CLIENT_SECRET,
    server_metadata_url="https://accounts.google.com/.well-known/openid-configuration",
    client_kwargs={"scope": "openid email profile"},
)

# Books one user may start per day, on top of the $0.99 each costs: a cap
# on how fast one account can spend Gemini money.
BOOKS_PER_DAY = int(os.environ.get("BOOKS_PER_DAY", "10"))
# Times on the My books shelf are shown in the shop's time zone (Render runs in UTC).
SHOP_TZ = ZoneInfo(os.environ.get("SHOP_TIMEZONE", "America/New_York"))


def _safe_next(target: str) -> str:
    """Only send people back to a page on this site after signing in."""
    return target if target.startswith("/") and not target.startswith("//") else "/"


def _user_id(request: Request) -> int:
    return request.state.user_id


@app.middleware("http")
async def require_login(request: Request, call_next):
    """Signed-in check plus one log line per request."""
    started = time.perf_counter()
    path = request.url.path
    user_id = request.session.get("user_id")
    request.state.user_id = user_id

    if user_id is None and not path.startswith(OPEN_PATHS):
        if request.method == "GET" and not path.endswith("/status"):
            response = RedirectResponse(f"/login?next={quote(path)}", status_code=303)
        else:
            response = JSONResponse({"detail": "Please sign in first."}, status_code=401)
    else:
        response = await call_next(request)

    if not path.startswith("/static/"):
        quiet = path.endswith("/status") or "/art/" in path or "/thumb/" in path or path == "/healthz"
        log.log(
            logging.DEBUG if quiet else logging.INFO,
            "%s %s -> %s %.0fms user=%s",
            request.method, path, response.status_code,
            (time.perf_counter() - started) * 1000, user_id,
        )
    return response


# Added after the middleware above, so it wraps it: the session is already
# decoded by the time require_login runs.
app.add_middleware(
    SessionMiddleware,
    secret_key=SESSION_SECRET,
    max_age=SESSION_DAYS * 24 * 3600,
    same_site="lax",
    https_only=PUBLIC_URL.startswith("https://"),
)


@app.get("/healthz")
def healthz():
    return {"ok": True}


@app.get("/privacy", response_class=HTMLResponse)
def privacy(request: Request):
    """Public: Google's consent screen links here."""
    return templates.TemplateResponse(request, "privacy.html", {})


@app.get("/login", response_class=HTMLResponse)
def login_page(request: Request, next: str = "/", error: str = ""):
    return templates.TemplateResponse(
        request,
        "login.html",
        {"next": _safe_next(next), "error": error, "google": bool(GOOGLE_CLIENT_ID), "dev_login": DEV_LOGIN},
    )


@app.get("/auth/google")
async def auth_google(request: Request, next: str = "/"):
    if not GOOGLE_CLIENT_ID:
        raise HTTPException(503, "Google sign-in isn't set up on this server.")
    request.session["next"] = _safe_next(next)
    redirect_uri = f"{PUBLIC_URL}/auth/callback" if PUBLIC_URL else str(request.url_for("auth_callback"))
    return await oauth.google.authorize_redirect(request, redirect_uri, prompt="select_account")


@app.get("/auth/callback", name="auth_callback")
async def auth_callback(request: Request):
    try:
        token = await oauth.google.authorize_access_token(request)
    except OAuthError as exc:
        log.warning("Google sign-in failed: %s", exc.error)
        return RedirectResponse(f"/login?error={quote('Google sign-in did not finish. Please try again.')}", status_code=303)
    info = token.get("userinfo") or {}
    if not info.get("sub") or not info.get("email_verified"):
        return RedirectResponse(f"/login?error={quote('That Google account has no verified email.')}", status_code=303)
    return _sign_in(request, info["sub"], info["email"], info.get("name", ""), info.get("picture", ""))


@app.post("/auth/dev")
def auth_dev(request: Request):
    if not DEV_LOGIN:
        raise HTTPException(404)
    return _sign_in(request, "dev-user", "test@example.com", "Test User", "")


def _sign_in(request: Request, sub: str, email: str, name: str, picture: str) -> RedirectResponse:
    with db.session() as s:
        user = s.scalar(select(db.User).where(db.User.google_sub == sub))
        if user is None:
            user = db.User(google_sub=sub, email=email, name=name, picture=picture)
            s.add(user)
            kind = "signup"
        else:
            user.email, user.name, user.picture, user.last_login = email, name, picture, db.now()
            kind = "login"
        s.commit()
        user_id = user.id
    next_url = _safe_next(request.session.pop("next", "/"))
    request.session.clear()
    request.session["user_id"] = user_id
    request.session["name"] = name or email
    request.session["email"] = email
    log.info("%s user=%s email=%s", kind, user_id, email)
    db.record(kind, user_id=user_id, detail=email)
    return RedirectResponse(next_url, status_code=303)


@app.post("/logout")
def logout(request: Request):
    log.info("logout user=%s", request.session.get("user_id"))
    request.session.clear()
    return RedirectResponse("/login", status_code=303)



# ---------- The form ----------

ABOUT_LIMITS = {"name": 40, "age": 10, "favorites": 120, "about": 300}
EDIT_MAX = 200
# Rough seconds one picture takes, only to animate a drawing bar between
# polls. The bar never claims done until the picture really is.
EXPECTED_SECONDS = 4 if imagegen.FAKE_IMAGES else 18

STORY_CHOICES = [
    {"key": "jack", "title": STORIES["jack"].title, "icon": "🌱", "blurb": "Magic beans, a giant and a hen that lays golden eggs."},
    {"key": "red", "title": STORIES["red"].title, "icon": "🧺", "blurb": "A red cape, a basket for Grandma and a very sly wolf."},
]


def _shrink_photo(photo_bytes: bytes) -> bytes:
    out = BytesIO()
    imagegen.load_image(photo_bytes).save(out, "JPEG", quality=90)
    return out.getvalue()


def _books_today(user_id: int) -> int:
    return db.books_started_since(user_id, db.now() - timedelta(days=1))


def _stamp(when) -> int:
    return int(when.timestamp()) if when else 0


def _shelf(user_id: int) -> list[dict]:
    """The user's books, newest first."""
    with db.session() as s:
        rows = s.execute(
            select(db.Book.id, db.Book.about, db.Book.story, db.Book.status, db.Book.created_at,
                   db.Book.pdf.is_not(None), db.Book.reference_data.is_not(None))
            .where(db.Book.user_id == user_id).order_by(db.Book.created_at.desc())
        ).all()
        problems = dict(s.execute(
            select(db.PageArt.book_id, func.count()).where(
                db.PageArt.book_id.in_([r[0] for r in rows]),
                (db.PageArt.status == "error") | (db.PageArt.data.is_(None)))
            .group_by(db.PageArt.book_id)
        ).all())
        firsts = dict(s.execute(
            select(db.PageArt.book_id, db.PageArt.finished_at).where(
                db.PageArt.book_id.in_([r[0] for r in rows]), db.PageArt.number == 1,
                db.PageArt.thumb.is_not(None))
        ).all())
    shelf = []
    for book_id, about, story, status, created, has_pdf, has_hero in rows:
        local = created.astimezone(SHOP_TZ)
        shelf.append({
            "id": book_id,
            "code": book_id[:6].upper(),
            "name": about.get("name", ""),
            "story": STORIES[story].title if story in STORIES else "An older book",
            "created": f"{local:%b} {local.day}, {local:%I:%M %p}".replace(" 0", " "),
            "missing": problems.get(book_id, 0) if status == "ready" else 0,
            "hero": f"/book/{book_id}/reference" if has_hero else None,
            "status": status,
            "pdf": has_pdf,
            "thumb": f"/book/{book_id}/thumb/1?v={_stamp(firsts[book_id])}" if book_id in firsts else None,
        })
    return shelf


def _form_context(request: Request, **extra) -> dict:
    uid = ui.user_id(request)
    account = ui.account(request)
    return {
        "stories": STORY_CHOICES,
        "about_limits": ABOUT_LIMITS,
        "account": account,
        "my_books": _shelf(uid),
        "price": pricing.BOOK_PRICE_CENTS,
        "can_afford": account["balance"] >= pricing.BOOK_PRICE_CENTS,
        "books_left": max(0, BOOKS_PER_DAY - _books_today(uid)),
        "books_per_day": BOOKS_PER_DAY,
        "stories_ready": {key: len(pipeline.scenes(key)) == 20 for key in STORIES},
        **extra,
    }


@app.get("/", response_class=HTMLResponse)
def index(request: Request):
    return templates.TemplateResponse(request, "index.html", _form_context(request))


@app.post("/about/check")
async def about_check(request: Request):
    """The form asks this before uploading, so a rejected name doesn't cost
    the person their chosen photo."""
    form = await request.form()
    about = {key: str(form.get(key, "")).strip()[:limit] for key, limit in ABOUT_LIMITS.items()}
    problem = await asyncio.to_thread(checks.check_about, about)
    return JSONResponse({"ok": problem is None, "message": problem or ""})


@app.post("/generate")
async def generate(request: Request, photo: UploadFile, name: str = Form(...)):
    uid = ui.user_id(request)
    form = await request.form()
    story = str(form.get("story", DEFAULT_STORY))
    story = story if story in STORIES else DEFAULT_STORY
    pronoun = str(form.get("pronoun", "they"))
    pronoun = pronoun if pronoun in PRONOUNS else "they"
    about = {key: str(form.get(key, "")).strip()[:limit] for key, limit in ABOUT_LIMITS.items()}

    def again(message: str, code: int = 400):
        filled = {**about, "story": story, "pronoun": pronoun}
        return templates.TemplateResponse(request, "index.html", _form_context(request, error=message, form=filled),
                                          status_code=code)

    problem = await asyncio.to_thread(checks.check_about, about)
    if problem:
        db.record("about_rejected", user_id=uid, detail=problem[:200])
        return again(problem)
    if _books_today(uid) >= BOOKS_PER_DAY:
        return again(f"You've made {BOOKS_PER_DAY} books today. Come back tomorrow for more.", 429)
    if len(pipeline.scenes(story)) < 20:
        return again("That story isn't ready yet. Please pick the other one.", 503)
    try:
        photo_bytes = _shrink_photo(await photo.read())
    except Exception:
        return again("That file doesn't look like a photo we can read.")

    book_id = uuid.uuid4().hex
    with db.session() as s:
        # Check and charge in the same transaction that creates the book.
        if db.balance_cents(s, uid) < pricing.BOOK_PRICE_CENTS:
            return RedirectResponse("/wallet?msg=low", status_code=303)
        s.add(db.Book(
            id=book_id, user_id=uid, about=about, story=story, pronoun=pronoun, stage="hero",
            style_label="house", style_text=STYLE, photo=photo_bytes,
            pages=[db.PageArt(number=n) for n in range(1, 21)],
        ))
        wallet.charge_book(s, uid, book_id)
        s.commit()
    log.info("book=%s started by user=%s story=%s", book_id, uid, story)
    db.record("book_started", user_id=uid, book_id=book_id, detail=story)
    _spawn(pipeline.build(book_id))
    return RedirectResponse(f"/book/{book_id}", status_code=303)


# Background jobs are kept here so they aren't garbage collected mid-run.
_TASKS: set[asyncio.Task] = set()


def _spawn(coro) -> None:
    task = asyncio.create_task(coro)
    _TASKS.add(task)
    task.add_done_callback(_TASKS.discard)


# ---------- A book ----------


def _owned(s, book_id: str, user_id: int) -> db.Book:
    row = s.get(db.Book, book_id)
    if row is None or row.user_id != user_id:
        raise HTTPException(404, "There's no book here. It may have been deleted.")
    return row


STAGE_LABELS = [
    ("hero", "Drawing {name} as the hero"),
    ("pages", "Putting {name} into all 20 pages"),
    ("checking", "Checking every picture, redrawing any that fail"),
    ("layout", "Placing the words where they're clear"),
    ("binding", "Binding the PDF"),
]


def _status(row: db.Book) -> dict:
    """Everything the progress page shows, from the saved state."""
    story = STORIES[row.story]
    now = db.now()
    tiles = []
    for p in sorted(row.pages, key=lambda p: p.number):
        elapsed = None
        if p.status in ("drawing", "checking") and p.started_at:
            started = p.started_at if p.started_at.tzinfo else p.started_at.replace(tzinfo=now.tzinfo)
            elapsed = (now - started).total_seconds()
        tiles.append({
            "number": p.number,
            "status": p.status,
            "attempt": p.attempts or 0,
            "chosen": p.chosen_attempt,
            "hero": story.page(p.number).hero is not None,
            "thumb": f"/book/{row.id}/thumb/{p.number}?v={_stamp(p.finished_at)}" if p.thumb else None,
            "problems": p.warnings or [],
            "error": p.error,
            "elapsed": elapsed,
        })
    drawn = sum(t["status"] in ("checking", "done") for t in tiles)
    done = sum(t["status"] == "done" for t in tiles)
    errors = sum(t["status"] == "error" for t in tiles)
    redrawing = sum(t["status"] == "drawing" and t["attempt"] > 1 for t in tiles)
    finished = done + errors
    name = row.about.get("name", "")
    hero_done = row.reference_status == "done"
    stage = row.stage or "hero"
    counts = {
        "hero": "done" if hero_done else "",
        "pages": f"{drawn} of 20 drawn",
        "checking": f"{done} of 20 passed" + (f" · {redrawing} redrawing" if redrawing else ""),
        "layout": f"{done} of 20 placed",
        "binding": "ready" if row.pdf else "",
    }
    # Which stage is active. Drawing, checking and placing overlap (each page
    # goes through all three on its own), so they're shown as active
    # together while pages are still in flight.
    states = {}
    for key in ("hero", "pages", "checking", "layout", "binding"):
        if stage == "hero":
            states[key] = "active" if key == "hero" else "waiting"
        elif stage == "pages":
            if key == "hero":
                states[key] = "done"
            elif key == "binding":
                states[key] = "waiting"
            elif key == "pages":
                states[key] = "done" if drawn + errors >= 20 else "active"
            else:
                states[key] = "done" if finished >= 20 else ("active" if drawn else "waiting")
        elif stage == "binding":
            states[key] = "active" if key == "binding" else "done"
        else:
            states[key] = "done"
    stages = [{"key": k, "label": label.format(name=name), "state": states[k], "count": counts[k]}
              for k, label in STAGE_LABELS]
    progress = (1 if hero_done else 0) + finished + (1 if stage == "done" else 0)
    return {
        "status": row.status,
        "stage": stage,
        "error": row.error,
        "stages": stages,
        "tiles": tiles,
        "hero_thumb": f"/book/{row.id}/reference" if row.reference_data else None,
        "fraction": progress / 22,
        "expected_seconds": EXPECTED_SECONDS,
    }


@app.get("/book/{book_id}/status")
def book_status(request: Request, book_id: str):
    with db.session() as s:
        return _status(_owned(s, book_id, ui.user_id(request)))


@app.get("/book/{book_id}", response_class=HTMLResponse)
def show_book(request: Request, book_id: str):
    uid = ui.user_id(request)
    with db.session() as s:
        row = _owned(s, book_id, uid)
        if row.story not in STORIES:
            return templates.TemplateResponse(request, "old_book.html", {"account": ui.account(request)})
        story = STORIES[row.story]
        context = {"book_id": book_id, "about": row.about, "story": story, "account": ui.account(request),
                   "price": pricing.BOOK_PRICE_CENTS}
        if row.status in ("generating", "failed"):
            return templates.TemplateResponse(request, "progress.html", {**context, **_status(row)})
        pages = []
        for p in sorted(row.pages, key=lambda p: p.number):
            pages.append({
                "number": p.number,
                "slot": template.slot(p.number),
                "words": story.words(p.number, row.about["name"], row.pronoun or "they"),
                "image": f"/book/{book_id}/art/{p.number}?v={_stamp(p.finished_at)}" if p.data else None,
                "thumb": f"/book/{book_id}/thumb/{p.number}?v={_stamp(p.finished_at)}" if p.thumb else None,
                "plan": p.layout,
                "attempts": p.attempts or 0,
                "chosen": p.chosen_attempt or 0,
                "hero": story.page(p.number).hero is not None,
                "warnings": p.warnings or [],
                "error": p.error,
            })
        return templates.TemplateResponse(request, "result.html", {
            **context,
            "portrait": f"/book/{book_id}/reference",
            "pages": pages,
            "has_pdf": row.pdf is not None,
            "pdf_mb": round(len(row.pdf) / 1e6, 1) if row.pdf else 0,
            "edit_max": EDIT_MAX,
            "failed": [p["number"] for p in pages if p["error"] and not p["image"]],
            "code": book_id[:6].upper(),
            "created": (lambda t: f"{t:%b} {t.day}, {t:%I:%M %p}".replace(" 0", " "))(row.created_at.astimezone(SHOP_TZ)),
            "copyright": book.copyright_lines(STORIES[row.story], row.about, row.created_at),
            "refunded": wallet.book_refunded(s, book_id),
            "msg": request.query_params.get("msg", ""),
        })


def _image_response(data: bytes | None) -> Response:
    if not data:
        raise HTTPException(404, "Not drawn yet.")
    # Private: these are pictures of someone's child. URLs carry ?v= so a
    # redrawn page gets a new URL and can be cached hard.
    return Response(data, media_type="image/jpeg",
                    headers={"Cache-Control": "private, max-age=31536000, immutable"})


def _page_column(request: Request, book_id: str, number: int, column):
    with db.session() as s:
        _owned(s, book_id, ui.user_id(request))
        return _image_response(s.scalar(select(column).where(
            db.PageArt.book_id == book_id, db.PageArt.number == number)))


@app.get("/book/{book_id}/art/{number}")
def book_art(request: Request, book_id: str, number: int):
    return _page_column(request, book_id, number, db.PageArt.data)


@app.get("/book/{book_id}/thumb/{number}")
def book_thumb(request: Request, book_id: str, number: int):
    return _page_column(request, book_id, number, db.PageArt.thumb)


@app.get("/book/{book_id}/reference")
def book_reference(request: Request, book_id: str):
    with db.session() as s:
        row = _owned(s, book_id, ui.user_id(request))
        return _image_response(row.reference_data)


def _start_change(request: Request, book_id: str, numbers: int | list[int]) -> None:
    numbers = [numbers] if isinstance(numbers, int) else numbers
    if not numbers or not all(1 <= n <= 20 for n in numbers):
        raise HTTPException(404, "No such page.")
    with db.session() as s:
        row = _owned(s, book_id, ui.user_id(request))
        if row.status != "ready" or not row.reference_data:
            raise HTTPException(409, "This book is busy. Wait for it to finish, then try again.")
        row.status, row.stage, row.pdf = "generating", "pages", None
        for page in row.pages:
            if page.number in numbers:
                page.status, page.error = "pending", ""
        s.commit()


@app.post("/book/{book_id}/page/{number}/redo")
async def redo_page(request: Request, book_id: str, number: int):
    """Redraw one page (up to 3 checked generations), then rebind."""
    _start_change(request, book_id, number)
    log.info("book=%s page=%s redraw", book_id, number)
    db.record("redraw", user_id=ui.user_id(request), book_id=book_id, detail=f"page {number}")
    _spawn(pipeline.redraw(book_id, number))
    return RedirectResponse(f"/book/{book_id}", status_code=303)


@app.post("/book/{book_id}/redo")
async def redo_pages(request: Request, book_id: str):
    """Redraw the ticked pages together (each up to 3 checked tries), then rebind once."""
    form = await request.form()
    with db.session() as s:
        story = STORIES[_owned(s, book_id, ui.user_id(request)).story]
    numbers = sorted({int(v) for v in form.getlist("page") if str(v).isdigit()})
    numbers = [n for n in numbers if 1 <= n <= 20 and story.page(n).hero is not None]
    if not numbers:
        return RedirectResponse(f"/book/{book_id}?msg=none#redraw", status_code=303)
    _start_change(request, book_id, numbers)
    log.info("book=%s pages=%s redraw", book_id, numbers)
    db.record("redraw", user_id=ui.user_id(request), book_id=book_id, detail=f"pages {numbers}")
    _spawn(pipeline.redraw(book_id, numbers))
    return RedirectResponse(f"/book/{book_id}", status_code=303)


@app.post("/book/{book_id}/page/{number}/edit")
async def edit_page(request: Request, book_id: str, number: int, instruction: str = Form(...)):
    """Change one thing on a page, keeping the rest, then rebind."""
    instruction = instruction.strip()[:EDIT_MAX]
    if not instruction:
        return RedirectResponse(f"/book/{book_id}#page-{number}", status_code=303)
    _start_change(request, book_id, number)
    log.info("book=%s page=%s edit: %s", book_id, number, instruction)
    db.record("edit", user_id=ui.user_id(request), book_id=book_id, detail=f"page {number}: {instruction}")
    _spawn(pipeline.redraw(book_id, number, instruction))
    return RedirectResponse(f"/book/{book_id}", status_code=303)


@app.post("/book/{book_id}/refund")
def refund_book(request: Request, book_id: str):
    """Ask for this book's $0.99 back: credited to the balance at once."""
    uid = ui.user_id(request)
    with db.session() as s:
        row = _owned(s, book_id, uid)
        if row.status == "generating":
            raise HTTPException(409, "Wait for the book to finish first.")
    done = wallet.refund_book(uid, book_id, "asked for by the reader")
    return RedirectResponse(f"/book/{book_id}?msg={'refunded' if done else 'already'}", status_code=303)


@app.post("/book/{book_id}/delete")
def delete_book(request: Request, book_id: str):
    """Delete a book and the photo it was made from."""
    uid = ui.user_id(request)
    with db.session() as s:
        row = _owned(s, book_id, uid)
        if row.status == "generating":
            raise HTTPException(409, "Wait for the book to finish drawing, then delete it.")
        orders = s.scalars(select(db.PrintOrder).where(db.PrintOrder.book_id == book_id)).all()
        if any(o.status in ("placing", "placed") for o in orders):
            raise HTTPException(409, "This book has a printed copy on order. Cancel that order first.")
        for order in orders:
            s.delete(order)
        s.delete(row)
        s.commit()
    log.info("book=%s deleted by user=%s", book_id, uid)
    db.record("book_deleted", user_id=uid, book_id=book_id)
    return RedirectResponse("/", status_code=303)


@app.get("/book/{book_id}/pdf")
def download_pdf(request: Request, book_id: str, inline: int = 0):
    """The PDF is built once when the book finishes and stored with it, so
    this is just a read: instant, on any later visit."""
    uid = ui.user_id(request)
    with db.session() as s:
        row = _owned(s, book_id, uid)
        if row.pdf is None:
            raise HTTPException(409, "The PDF isn't ready. Redraw any missing pages first.")
        pdf, name, title = row.pdf, row.about["name"], STORIES[row.story].title
    db.record("download", user_id=uid, book_id=book_id)
    filename = f"{title.replace(' ', '')}-{name}.pdf".encode("ascii", "ignore").decode().replace('"', "")
    return Response(pdf, media_type="application/pdf",
                    headers={"Content-Disposition": f'{"inline" if inline else "attachment"}; filename="{filename}"'})
