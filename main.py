import asyncio
import logging
import os
import secrets
import time
import uuid
from collections import OrderedDict
from dataclasses import dataclass
from datetime import timedelta
from io import BytesIO
from pathlib import Path
from urllib.parse import quote

from dotenv import load_dotenv

load_dotenv()

from authlib.integrations.starlette_client import OAuth, OAuthError
from contextlib import asynccontextmanager
from fastapi import FastAPI, Form, HTTPException, Request, UploadFile
from fastapi.responses import HTMLResponse, JSONResponse, RedirectResponse, Response
from fastapi.staticfiles import StaticFiles
from fastapi.templating import Jinja2Templates
from PIL import Image
from sqlalchemy import select
from starlette.middleware.sessions import SessionMiddleware

import book
import db
import imagegen
from story import COVER, DEFAULT_STYLE, STYLES, pages_to_build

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
    _recover_interrupted()
    log.info("Started: database=%s fake_images=%s", db.DATABASE_URL.split("://")[0], imagegen.FAKE_IMAGES)
    yield


app = FastAPI(lifespan=lifespan)
app.mount("/static", StaticFiles(directory="static"), name="static")
templates = Jinja2Templates(directory="templates")
# Appended to the stylesheet URL so browsers fetch the new CSS after a deploy
# instead of reusing a cached copy.
templates.env.globals["static_version"] = int(Path("static/style.css").stat().st_mtime)
templates.env.globals["fake_images"] = imagegen.FAKE_IMAGES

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
PUBLIC_URL = os.environ.get("PUBLIC_URL", "").rstrip("/")
DEV_LOGIN = os.environ.get("DEV_LOGIN") == "1"
SESSION_SECRET = os.environ.get("SESSION_SECRET") or secrets.token_hex(32)
SESSION_DAYS = 30
OPEN_PATHS = ("/login", "/auth/", "/static/", "/healthz", "/privacy")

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

# Books one user may start per day. Each is ~6 image calls.
BOOKS_PER_DAY = int(os.environ.get("BOOKS_PER_DAY", "5"))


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
        quiet = path.endswith("/status") or "/art/" in path or path == "/healthz"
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


def _account(request: Request) -> dict:
    return {"name": request.session.get("name", ""), "email": request.session.get("email", "")}


# ---------- The form ----------

# Customization groups shown on the form. Each option maps a short label
# (what the user sees and submits) to the phrase inserted into the prompt.
# The first choice is the default. Only these exact labels are accepted.
# These shape the one reference image, so they apply to every page.
CHARACTER_OPTIONS = [
    {
        "name": "outfit",
        "label": "Outfit",
        "choices": {
            "Farm clothes": "a simple rust-red linen tunic, brown trousers, a rope belt and worn leather boots",
            "Knight": "shining knight's armor with a small blue tunic over it",
            "Royalty": "an elegant royal outfit with a small golden crown",
            "Wizard": "a flowing starry wizard's robe",
            "Explorer": "a rugged explorer's outfit with boots and a rope coiled at the hip",
            "My own clothes": "the same clothes they are wearing in the photo",
        },
    },
    {
        "name": "accessory",
        "label": "Accessory",
        "choices": {
            "None": "",
            "Feathered hat": "a jaunty hat with a feather",
            "Cape": "a flowing cape",
            "Satchel": "a leather satchel bag",
            "Flower crown": "a crown of wildflowers",
            "Scarf": "a cozy knitted scarf",
        },
    },
]

# Max lengths for the About Me fields.
ABOUT_LIMITS = {"name": 40, "age": 10, "favorites": 120, "about": 300}
EDIT_MAX = 200

PDF_FILENAME = "JackAndTheBeanstalk.pdf"

# Seconds between starting each page's image call, so they don't all hit
# Gemini's per-minute rate limit in the same instant.
STAGGER_SECONDS = 1.0

# Rough seconds one picture takes, used only to animate each row's bar while
# it draws. The bar never claims done until the picture really is.
EXPECTED_SECONDS = 4 if imagegen.FAKE_IMAGES else 25

# Stored pictures are JPEG: a fifth the size of the model's PNGs, and the PDF
# re-encodes to JPEG anyway.
JPEG_QUALITY = 92


def _pick(group: dict, submitted: str | None) -> str:
    """Return the prompt phrase, falling back to the default choice."""
    choices = group["choices"]
    label = submitted if submitted in choices else next(iter(choices))
    return choices[label]


def _specs() -> list:
    """What each art slot depicts: the cover, then the storyboard pages."""
    return [COVER, *pages_to_build()]


def _shrink_photo(photo_bytes: bytes) -> bytes:
    out = BytesIO()
    imagegen.load_image(photo_bytes).save(out, "JPEG", quality=90)
    return out.getvalue()


def _jpeg(data: bytes) -> bytes:
    out = BytesIO()
    Image.open(BytesIO(data)).convert("RGB").save(out, "JPEG", quality=JPEG_QUALITY)
    return out.getvalue()


def _form_context(request: Request, **extra) -> dict:
    return {
        "styles": STYLES,
        "character_options": CHARACTER_OPTIONS,
        "about_limits": ABOUT_LIMITS,
        "account": _account(request),
        "my_books": _my_books(_user_id(request)),
        "books_left": max(0, BOOKS_PER_DAY - _books_today(_user_id(request))),
        "books_per_day": BOOKS_PER_DAY,
        **extra,
    }


def _books_today(user_id: int) -> int:
    return db.books_started_since(user_id, db.now() - timedelta(days=1))


def _my_books(user_id: int) -> list[dict]:
    """The user's books, newest first, for the shelf on the home page."""
    with db.session() as s:
        rows = s.scalars(
            select(db.Book).where(db.Book.user_id == user_id).order_by(db.Book.created_at.desc())
        ).all()
        shelf = []
        for row in rows:
            cover = next((p for p in row.pages if p.number == 0), None)
            shelf.append({
                "id": row.id,
                "name": row.about.get("name", ""),
                "style": row.style_label,
                "created": f"{row.created_at:%b} {row.created_at.day}",
                "status": row.status,
                "cover": f"/book/{row.id}/art/0?v={_version(cover)}" if cover and cover.data else None,
                "portrait": f"/book/{row.id}/reference" if row.reference_data else None,
            })
        return shelf


def _version(page: db.PageArt | None) -> int:
    """Changes whenever a page is redrawn, so browsers drop the cached copy."""
    return int(page.finished_at.timestamp()) if page and page.finished_at else 0


# ---------- Drawing ----------


@dataclass
class Job:
    """What every picture of one book is drawn from, loaded once."""

    book_id: str
    user_id: int
    name: str
    style: str
    photo: bytes
    reference: bytes


def _job(row: db.Book) -> Job:
    return Job(row.id, row.user_id, row.about["name"], row.style_text, row.photo, row.reference_data)


async def _inspect(data: bytes) -> dict:
    try:
        return await asyncio.to_thread(imagegen.inspect_page, data)
    except Exception:
        log.exception("Page inspection failed")
        # Couldn't tell: no obstacles known, no checks possible.
        return {"faces": [], "text": [], "beans": None}


def _problems(spec, seen: dict) -> list[str]:
    """What's wrong with a drawn page, in words for the person reading it."""
    problems = []
    if seen["text"]:
        problems.append(
            "The picture has lettering drawn into it, which can clash with the "
            "story text. Redraw the page to try again."
        )
    if spec.beans and seen["beans"] is not None and seen["beans"] != spec.beans:
        problems.append(
            f"This picture seems to show {seen['beans']} beans, but the story "
            f"says {spec.beans}. Redraw the page to try again."
        )
    return problems


def _art(job: Job, spec, data: bytes, seen: dict) -> dict:
    """A drawn page plus where its text goes - clear of faces and of any
    lettering the model drew - and anything still wrong with it."""
    obstacles = seen["faces"] + seen["text"]
    return {
        "mime": "image/jpeg",
        "data": _jpeg(data),
        "layout": book.layout(spec, job.name, obstacles),
        "warnings": _problems(spec, seen),
    }


def _set_status(book_id: str, number: int, status: str) -> None:
    with db.session() as s:
        page = s.scalar(select(db.PageArt).where(db.PageArt.book_id == book_id, db.PageArt.number == number))
        page.status = status
        if status == "drawing":
            page.started_at, page.error = db.now(), ""
        s.commit()


def _save_art(book_id: str, number: int, art: dict) -> None:
    """Store a finished (or failed) picture. A failed redraw or edit keeps the
    picture that was already there and just shows the error beside it."""
    with db.session() as s:
        page = s.scalar(select(db.PageArt).where(db.PageArt.book_id == book_id, db.PageArt.number == number))
        if "data" in art:
            page.mime, page.data, page.layout = art["mime"], art["data"], art["layout"]
            page.warnings = art.get("warnings", [])
        page.error = art.get("error", "")
        page.status = "done" if page.data else "error"
        page.finished_at = db.now()
        s.commit()
    _PDF_CACHE.pop(book_id, None)


async def _render(job: Job, spec, delay: float = 0) -> dict:
    """Draw a page. If it breaks the story (wrong bean count) or has lettering
    in it, draw it once more and keep whichever came out better."""
    await asyncio.sleep(delay)
    await asyncio.to_thread(_set_status, job.book_id, spec.number, "drawing")
    started = time.perf_counter()
    best = None
    for attempt in range(2):
        try:
            _, data = await asyncio.to_thread(
                imagegen.render_page, job.reference, job.photo, spec, job.style
            )
        except Exception as exc:
            log.warning("book=%s page=%s draw failed: %s", job.book_id, spec.number, exc)
            if best is None:
                db.record("page_error", user_id=job.user_id, book_id=job.book_id, detail=f"page {spec.number}: {exc}")
                return {"error": str(exc)}
            break
        await asyncio.to_thread(_set_status, job.book_id, spec.number, "checking")
        seen = await _inspect(data)
        problems = _problems(spec, seen)
        if best is None or len(problems) < len(best[2]):
            best = (data, seen, problems)
        if not problems:
            break
        log.info("book=%s page=%s attempt %s problems: %s", job.book_id, spec.number, attempt + 1, problems)
    data, seen, _ = best
    log.info("book=%s page=%s drawn in %.1fs", job.book_id, spec.number, time.perf_counter() - started)
    return _art(job, spec, data, seen)


async def _draw_slot(job: Job, spec, delay: float = 0) -> None:
    try:
        art = await _render(job, spec, delay)
    except Exception as exc:  # Anything unexpected still ends the row.
        log.exception("book=%s page=%s crashed", job.book_id, spec.number)
        art = {"error": f"Something went wrong drawing this page: {exc}"}
    await asyncio.to_thread(_save_art, job.book_id, spec.number, art)


# Background jobs are kept here so they aren't garbage collected mid-run.
_TASKS: set[asyncio.Task] = set()


def _spawn(coro) -> None:
    task = asyncio.create_task(coro)
    _TASKS.add(task)
    task.add_done_callback(_TASKS.discard)


def _set_reference(book_id: str, **fields) -> None:
    with db.session() as s:
        row = s.get(db.Book, book_id)
        for key, value in fields.items():
            setattr(row, key, value)
        s.commit()


async def _build_book(book_id: str) -> None:
    """Draw a whole book in the background: the character reference first
    (every page copies it), then the cover and all pages side by side, each
    on its own thread. Every finished picture is saved as soon as it's done,
    which is what the progress page shows."""
    started = time.perf_counter()
    with db.session() as s:
        row = s.get(db.Book, book_id)
        user_id, photo, style = row.user_id, row.photo, row.style_text
        outfit, accessory = row.outfit, row.accessory

    await asyncio.to_thread(_set_reference, book_id, reference_status="drawing")
    try:
        mime, reference = await asyncio.to_thread(
            imagegen.make_reference, photo, style, outfit=outfit, accessory=accessory
        )
    except Exception as exc:
        log.warning("book=%s reference failed: %s", book_id, exc)
        message = f"Jack couldn't be drawn from this photo: {exc}"
        await asyncio.to_thread(_fail_book, book_id, message)
        db.record("book_failed", user_id=user_id, book_id=book_id, detail=str(exc))
        return
    await asyncio.to_thread(
        _set_reference, book_id, reference_mime=mime, reference_data=reference, reference_status="done"
    )
    log.info("book=%s reference drawn in %.1fs", book_id, time.perf_counter() - started)

    with db.session() as s:
        job = _job(s.get(db.Book, book_id))
    await asyncio.gather(*(
        _draw_slot(job, spec, delay=i * STAGGER_SECONDS) for i, spec in enumerate(_specs())
    ))

    with db.session() as s:
        row = s.get(db.Book, book_id)
        row.status = "ready"
        failed = [p.number for p in row.pages if p.status != "done"]
        s.commit()
    seconds = time.perf_counter() - started
    log.info("book=%s finished in %.1fs, failed pages: %s", book_id, seconds, failed or "none")
    db.record("book_ready", user_id=user_id, book_id=book_id, detail=f"{seconds:.0f}s, failed pages {failed}")


def _fail_book(book_id: str, message: str) -> None:
    with db.session() as s:
        row = s.get(db.Book, book_id)
        row.status, row.error, row.reference_status = "failed", message, "error"
        for page in row.pages:
            page.status, page.error = "error", "Skipped: the character reference didn't draw."
        s.commit()


def _recover_interrupted() -> None:
    """A restart or redeploy kills any book mid-drawing. Finish those books
    off with what they have, so they don't show a progress bar forever."""
    message = "The server restarted while this was being drawn. Press Redraw to try again."
    with db.session() as s:
        stuck = s.scalars(select(db.Book).where(db.Book.status == "generating")).all()
        for row in stuck:
            if not row.reference_data:
                row.status, row.error, row.reference_status = "failed", message, "error"
            else:
                row.status = "ready"
            for page in row.pages:
                if page.status != "done":
                    page.status, page.error = "error", message
        # A redraw interrupted on a finished book.
        for page in s.scalars(select(db.PageArt).where(db.PageArt.status.in_(("drawing", "checking")))).all():
            page.status = "done" if page.data else "error"
            page.error = "" if page.data else message
        s.commit()
        if stuck:
            log.warning("Recovered %d books interrupted by a restart", len(stuck))


# ---------- Pages ----------


def _owned(s, book_id: str, user_id: int) -> db.Book:
    row = s.get(db.Book, book_id)
    if row is None or row.user_id != user_id:
        raise HTTPException(404, "There's no book here. It may have been deleted.")
    return row


@app.get("/", response_class=HTMLResponse)
def index(request: Request):
    return templates.TemplateResponse(request, "index.html", _form_context(request))


@app.post("/generate")
async def generate(
    request: Request, photo: UploadFile, name: str = Form(...), style: str = Form(DEFAULT_STYLE)
):
    user_id = _user_id(request)
    form = await request.form()
    if style not in STYLES:
        style = DEFAULT_STYLE
    about = {
        key: str(form.get(key, "")).strip()[:limit]
        for key, limit in ABOUT_LIMITS.items()
    }
    if not about["name"]:
        return templates.TemplateResponse(
            request, "index.html", _form_context(request, error="Please tell us the child's name.")
        )
    if _books_today(user_id) >= BOOKS_PER_DAY:
        return templates.TemplateResponse(
            request, "index.html",
            _form_context(request, error=f"You've made {BOOKS_PER_DAY} books today. Come back tomorrow for more."),
            status_code=429,
        )
    phrases = {group["name"]: _pick(group, form.get(group["name"])) for group in CHARACTER_OPTIONS}

    try:
        photo_bytes = _shrink_photo(await photo.read())
    except Exception:
        return templates.TemplateResponse(
            request, "index.html", _form_context(request, error="That file doesn't look like a photo we can read.")
        )

    book_id = uuid.uuid4().hex
    with db.session() as s:
        s.add(db.Book(
            id=book_id,
            user_id=user_id,
            about=about,
            style_label=style,
            style_text=STYLES[style][1],
            outfit=phrases["outfit"],
            accessory=phrases["accessory"],
            photo=photo_bytes,
            pages=[db.PageArt(number=spec.number) for spec in _specs()],
        ))
        s.commit()
    log.info("book=%s started by user=%s style=%s", book_id, user_id, style)
    db.record("book_started", user_id=user_id, book_id=book_id, detail=style)
    _spawn(_build_book(book_id))
    return RedirectResponse(f"/book/{book_id}", status_code=303)


def _steps(row: db.Book) -> list[dict]:
    """One progress row per picture: the reference, the cover, each page."""
    specs = {spec.number: spec for spec in _specs()}
    steps = [{
        "key": "reference",
        "label": "Drawing Jack (the character every page copies)",
        "status": row.reference_status,
        "image": f"/book/{row.id}/reference" if row.reference_data else None,
        "error": row.error if row.reference_status == "error" else "",
        "elapsed": None,
    }]
    for page in row.pages:
        spec = specs.get(page.number)
        label = "The cover" if page.number == 0 else f"Page {page.number}: {spec.text if spec else ''}"
        elapsed = None
        if page.status in ("drawing", "checking") and page.started_at:
            started = page.started_at if page.started_at.tzinfo else page.started_at.replace(tzinfo=db.now().tzinfo)
            elapsed = (db.now() - started).total_seconds()
        steps.append({
            "key": str(page.number),
            "label": label[:90],
            "status": page.status,
            "image": f"/book/{row.id}/art/{page.number}?v={_version(page)}" if page.data else None,
            "error": page.error,
            "elapsed": elapsed,
        })
    return steps


@app.get("/book/{book_id}/status")
def book_status(request: Request, book_id: str):
    with db.session() as s:
        row = _owned(s, book_id, _user_id(request))
        steps = _steps(row)
        return {
            "status": row.status,
            "error": row.error,
            "steps": steps,
            "done": sum(step["status"] in ("done", "error") for step in steps),
            "total": len(steps),
            "expected_seconds": EXPECTED_SECONDS,
        }


@app.get("/book/{book_id}", response_class=HTMLResponse)
def show_book(request: Request, book_id: str):
    with db.session() as s:
        row = _owned(s, book_id, _user_id(request))
        if row.status in ("generating", "failed"):
            return templates.TemplateResponse(
                request,
                "progress.html",
                {
                    "book_id": book_id,
                    "about": row.about,
                    "steps": _steps(row),
                    "status": row.status,
                    "error": row.error,
                    "expected_seconds": EXPECTED_SECONDS,
                    "account": _account(request),
                },
            )

        entries = []
        for spec, page in zip(_specs(), row.pages):
            entry = {"page": spec, "error": page.error}
            if page.data:
                entry["image"] = f"/book/{book_id}/art/{page.number}?v={_version(page)}"
                entry["layout"] = page.layout
                entry["warnings"] = page.warnings or []
            entries.append(entry)

        return templates.TemplateResponse(
            request,
            "result.html",
            {
                "book_id": book_id,
                "about": row.about,
                "portrait": f"/book/{book_id}/reference",
                "cover": entries[0],
                "pages": entries[1:],
                "complete": all(page.data for page in row.pages),
                "edit_max": EDIT_MAX,
                "pdf_filename": PDF_FILENAME,
                "account": _account(request),
            },
        )


def _image_response(mime: str, data: bytes | None) -> Response:
    if not data:
        raise HTTPException(404, "Not drawn yet.")
    # Private: these are pictures of someone's child. URLs carry ?v= so a
    # redrawn page gets a fresh URL and can be cached hard.
    return Response(data, media_type=mime, headers={"Cache-Control": "private, max-age=86400"})


@app.get("/book/{book_id}/art/{number}")
def book_art(request: Request, book_id: str, number: int):
    with db.session() as s:
        _owned(s, book_id, _user_id(request))
        page = s.scalar(select(db.PageArt).where(db.PageArt.book_id == book_id, db.PageArt.number == number))
        if page is None:
            raise HTTPException(404, "No such page.")
        return _image_response(page.mime, page.data)


@app.get("/book/{book_id}/reference")
def book_reference(request: Request, book_id: str):
    with db.session() as s:
        row = _owned(s, book_id, _user_id(request))
        return _image_response(row.reference_mime, row.reference_data)


def _load_for_change(request: Request, book_id: str, number: int) -> tuple[Job, db.PageArt]:
    with db.session() as s:
        row = _owned(s, book_id, _user_id(request))
        if row.status != "ready" or not row.reference_data:
            raise HTTPException(409, "This book can't be changed right now.")
        page = next((p for p in row.pages if p.number == number), None)
        if page is None:
            raise HTTPException(404, "No such page.")
        return _job(row), page


@app.post("/book/{book_id}/page/{number}/redo")
async def redo_page(request: Request, book_id: str, number: int):
    """Redraw one page (0 = the cover) from scratch, from the same reference."""
    job, _ = _load_for_change(request, book_id, number)
    log.info("book=%s page=%s redraw", book_id, number)
    db.record("redraw", user_id=job.user_id, book_id=book_id, detail=f"page {number}")
    await _draw_slot(job, _specs()[number])
    return RedirectResponse(f"/book/{book_id}#page-{number}", status_code=303)


@app.post("/book/{book_id}/page/{number}/edit")
async def edit_page(request: Request, book_id: str, number: int, instruction: str = Form(...)):
    """Change one thing on a finished page (0 = the cover), keeping the rest."""
    job, page = _load_for_change(request, book_id, number)
    instruction = instruction.strip()[:EDIT_MAX]
    if page.data and instruction:
        log.info("book=%s page=%s edit: %s", book_id, number, instruction)
        db.record("edit", user_id=job.user_id, book_id=book_id, detail=f"page {number}: {instruction}")
        spec = _specs()[number]
        try:
            _, data = await asyncio.to_thread(
                imagegen.edit_page, page.data, job.reference, job.photo, job.style, instruction
            )
            # Checked and placed, but never redrawn: that would throw away
            # the edit the person asked for.
            art = _art(job, spec, data, await _inspect(data))
        except Exception as exc:
            log.warning("book=%s page=%s edit failed: %s", book_id, number, exc)
            art = {"error": f"Edit failed: {exc}"}
        await asyncio.to_thread(_save_art, book_id, number, art)
    return RedirectResponse(f"/book/{book_id}#page-{number}", status_code=303)


@app.post("/book/{book_id}/delete")
def delete_book(request: Request, book_id: str):
    """Delete a book and the photo it was made from."""
    with db.session() as s:
        row = _owned(s, book_id, _user_id(request))
        if row.status == "generating":
            raise HTTPException(409, "Wait for the book to finish drawing, then delete it.")
        s.delete(row)
        s.commit()
    _PDF_CACHE.pop(book_id, None)
    log.info("book=%s deleted by user=%s", book_id, _user_id(request))
    db.record("book_deleted", user_id=_user_id(request), book_id=book_id)
    return RedirectResponse("/", status_code=303)


# Recently built PDFs, so a repeat download is instant. Dropped whenever a
# page of that book changes.
_PDF_CACHE: OrderedDict[str, bytes] = OrderedDict()
PDF_CACHE_SIZE = 4


@app.get("/book/{book_id}/pdf")
async def download_pdf(request: Request, book_id: str):
    with db.session() as s:
        row = _owned(s, book_id, _user_id(request))
        if not row.reference_data or not all(page.data for page in row.pages):
            raise HTTPException(409, "Some pages are missing. Redo them before downloading.")
        pages = [(spec, page.data, page.layout) for spec, page in zip(_specs(), row.pages)]
        about, reference = row.about, row.reference_data

    pdf = _PDF_CACHE.get(book_id)
    if pdf is None:
        started = time.perf_counter()
        pdf = await asyncio.to_thread(book.build_pdf, pages, about, reference)
        log.info("book=%s PDF built in %.1fs, %.1f MB", book_id, time.perf_counter() - started, len(pdf) / 1e6)
        _PDF_CACHE[book_id] = pdf
        while len(_PDF_CACHE) > PDF_CACHE_SIZE:
            _PDF_CACHE.popitem(last=False)
    db.record("download", user_id=_user_id(request), book_id=book_id)
    return Response(
        pdf,
        media_type="application/pdf",
        headers={"Content-Disposition": f'attachment; filename="{PDF_FILENAME}"'},
    )
