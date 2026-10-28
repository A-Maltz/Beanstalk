import asyncio
import base64
import hashlib
import hmac
import os
import time
import uuid
from urllib.parse import quote
from io import BytesIO
from collections import OrderedDict
from dataclasses import dataclass, field
from pathlib import Path

from dotenv import load_dotenv

load_dotenv()

from fastapi import FastAPI, Form, HTTPException, Request, UploadFile
from fastapi.responses import HTMLResponse, RedirectResponse, Response
from fastapi.staticfiles import StaticFiles
from fastapi.templating import Jinja2Templates

import book
import imagegen
from story import COVER, DEFAULT_STYLE, STYLES, pages_to_build

app = FastAPI()
app.mount("/static", StaticFiles(directory="static"), name="static")
templates = Jinja2Templates(directory="templates")
# Appended to the stylesheet URL so browsers fetch the new CSS after a deploy
# instead of reusing a cached copy.
templates.env.globals["static_version"] = int(Path("static/style.css").stat().st_mtime)
templates.env.globals["fake_images"] = imagegen.FAKE_IMAGES

# ---------- Password gate ----------
#
# One shared password, from SITE_PASSWORD (in .env locally, in Render's
# Environment settings when deployed), keeps strangers and bots from running
# up the Gemini bill. Logging in sets a cookie derived from the password, so
# changing the password logs everyone out. Unset = no gate (local dev only).

SITE_PASSWORD = os.environ.get("SITE_PASSWORD", "")
AUTH_COOKIE = "beanstalk_auth"
AUTH_DAYS = 30
MAX_FAILED_LOGINS = 5
LOCKOUT_SECONDS = 300
OPEN_PATHS = ("/login", "/static/")

# Client address -> times of recent wrong passwords.
_failed_logins: dict[str, list[float]] = {}

if not SITE_PASSWORD:
    print("WARNING: SITE_PASSWORD is not set - the site is open to anyone.")


def _auth_token() -> str:
    return hmac.new(SITE_PASSWORD.encode(), b"beanstalk-site-access", hashlib.sha256).hexdigest()


def _client_ip(request: Request) -> str:
    # Render sits behind a proxy that puts the real address first here.
    forwarded = request.headers.get("x-forwarded-for", "")
    return forwarded.split(",")[0].strip() or (request.client.host if request.client else "?")


def _safe_next(target: str) -> str:
    """Only send people back to a page on this site after logging in."""
    return target if target.startswith("/") and not target.startswith("//") else "/"


@app.middleware("http")
async def require_password(request: Request, call_next):
    path = request.url.path
    if not SITE_PASSWORD or path.startswith(OPEN_PATHS):
        return await call_next(request)
    if hmac.compare_digest(request.cookies.get(AUTH_COOKIE, ""), _auth_token()):
        return await call_next(request)
    if request.method == "GET":
        return RedirectResponse(f"/login?next={quote(path)}", status_code=303)
    return Response("Please log in first.", status_code=401)


@app.get("/login", response_class=HTMLResponse)
def login_page(request: Request, next: str = "/"):
    return templates.TemplateResponse(request, "login.html", {"next": _safe_next(next)})


@app.post("/login")
async def login(request: Request, password: str = Form(""), next: str = Form("/")):
    ip = _client_ip(request)
    now = time.time()
    recent = [t for t in _failed_logins.get(ip, []) if now - t < LOCKOUT_SECONDS]
    if len(recent) >= MAX_FAILED_LOGINS:
        _failed_logins[ip] = recent
        return templates.TemplateResponse(
            request, "login.html",
            {"next": _safe_next(next), "error": "Too many wrong tries. Wait a few minutes and try again."},
            status_code=429,
        )
    if not SITE_PASSWORD or not hmac.compare_digest(password.encode(), SITE_PASSWORD.encode()):
        _failed_logins[ip] = recent + [now]
        return templates.TemplateResponse(
            request, "login.html",
            {"next": _safe_next(next), "error": "That password isn't right."},
            status_code=401,
        )
    _failed_logins.pop(ip, None)
    response = RedirectResponse(_safe_next(next), status_code=303)
    response.set_cookie(
        AUTH_COOKIE,
        _auth_token(),
        max_age=AUTH_DAYS * 24 * 3600,
        httponly=True,
        samesite="lax",
        secure=request.headers.get("x-forwarded-proto", request.url.scheme) == "https",
    )
    return response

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

# Finished books live in memory, newest last, until they're pushed out.
MAX_BOOKS = 10


@dataclass
class Book:
    about: dict
    style: str  # The style string, sent unchanged on every call for this book.
    photo: bytes  # The upload, upright and downscaled, kept for the face.
    reference: tuple[str, bytes]
    # art[0] is the cover, art[n] is page n. Each entry is {"mime", "data",
    # "layout"}, {"error"}, or both when an edit failed on a page that was
    # fine. "layout" says where the text goes (see book.layout).
    art: list[dict] = field(default_factory=list)
    # The built PDF, kept until a page changes so repeat downloads are instant.
    pdf: bytes | None = None


BOOKS: OrderedDict[str, Book] = OrderedDict()


def _data_url(mime_type: str, data: bytes) -> str:
    encoded = base64.b64encode(data).decode()
    return f"data:{mime_type};base64,{encoded}"


def _pick(group: dict, submitted: str | None) -> str:
    """Return the prompt phrase, falling back to the default choice."""
    choices = group["choices"]
    label = submitted if submitted in choices else next(iter(choices))
    return choices[label]


def _form_context(**extra) -> dict:
    return {
        "styles": STYLES,
        "character_options": CHARACTER_OPTIONS,
        "about_limits": ABOUT_LIMITS,
        **extra,
    }


def _get_book(book_id: str) -> Book:
    found = BOOKS.get(book_id)
    if found is None:
        raise HTTPException(404, "This book has expired. Please make a new one.")
    return found


def _specs() -> list:
    """What each art slot depicts: the cover, then the storyboard pages."""
    return [COVER, *pages_to_build()]


def _get_art(found: Book, number: int) -> dict:
    if not 0 <= number < len(found.art):
        raise HTTPException(404, "No such page.")
    return found.art[number]


def _shrink_photo(photo_bytes: bytes) -> bytes:
    out = BytesIO()
    imagegen.load_image(photo_bytes).save(out, "JPEG", quality=90)
    return out.getvalue()


async def _inspect(data: bytes) -> dict:
    try:
        return await asyncio.to_thread(imagegen.inspect_page, data)
    except Exception:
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


def _art(found: Book, spec, mime: str, data: bytes, seen: dict) -> dict:
    """A drawn page plus where its text goes - clear of faces and of any
    lettering the model drew - and anything still wrong with it."""
    obstacles = seen["faces"] + seen["text"]
    return {
        "mime": mime,
        "data": data,
        "layout": book.layout(spec, found.about["name"], obstacles),
        "warnings": _problems(spec, seen),
    }


async def _finished(found: Book, spec, mime: str, data: bytes) -> dict:
    """An edited page: checked and placed, but never redrawn, since that would
    throw away the edit the person asked for."""
    return _art(found, spec, mime, data, await _inspect(data))


async def _render(found: Book, spec, delay: float = 0) -> dict:
    """Draw a page. If it breaks the story (wrong bean count) or has lettering
    in it, draw it once more and keep whichever came out better."""
    await asyncio.sleep(delay)
    best = None
    for _ in range(2):
        try:
            mime, data = await asyncio.to_thread(
                imagegen.render_page, found.reference[1], found.photo, spec, found.style
            )
        except Exception as exc:
            if best is None:
                return {"error": str(exc)}
            break
        seen = await _inspect(data)
        problems = _problems(spec, seen)
        if best is None or len(problems) < len(best[3]):
            best = (mime, data, seen, problems)
        if not problems:
            break
    mime, data, seen, _ = best
    return _art(found, spec, mime, data, seen)


@app.get("/", response_class=HTMLResponse)
def index(request: Request):
    return templates.TemplateResponse(request, "index.html", _form_context())


@app.post("/generate")
async def generate(
    request: Request, photo: UploadFile, name: str = Form(...), style: str = Form(DEFAULT_STYLE)
):
    form = await request.form()
    if style not in STYLES:
        style = DEFAULT_STYLE
    style_text = STYLES[style][1]
    about = {
        key: str(form.get(key, "")).strip()[:limit]
        for key, limit in ABOUT_LIMITS.items()
    }
    if not about["name"]:
        return templates.TemplateResponse(
            request, "index.html", _form_context(error="Please tell us the child's name.")
        )
    phrases = {group["name"]: _pick(group, form.get(group["name"])) for group in CHARACTER_OPTIONS}

    try:
        photo_bytes = _shrink_photo(await photo.read())
    except Exception:
        return templates.TemplateResponse(
            request, "index.html", _form_context(error="That file doesn't look like a photo we can read.")
        )

    try:
        reference = await asyncio.to_thread(
            imagegen.make_reference,
            photo_bytes,
            style_text,
            outfit=phrases["outfit"],
            accessory=phrases["accessory"],
        )
    except Exception as exc:
        return templates.TemplateResponse(
            request, "index.html", _form_context(error=str(exc))
        )

    found = Book(about=about, style=style_text, photo=photo_bytes, reference=reference)
    # The cover and every page are drawn from the same reference, so they
    # can run side by side, started a moment apart.
    found.art = list(await asyncio.gather(*(
        _render(found, spec, delay=i * STAGGER_SECONDS) for i, spec in enumerate(_specs())
    )))

    book_id = uuid.uuid4().hex
    BOOKS[book_id] = found
    while len(BOOKS) > MAX_BOOKS:
        BOOKS.popitem(last=False)

    return RedirectResponse(f"/book/{book_id}", status_code=303)


@app.get("/book/{book_id}", response_class=HTMLResponse)
def show_book(request: Request, book_id: str):
    found = _get_book(book_id)
    entries = []
    for spec, art in zip(_specs(), found.art):
        entry = {"page": spec, "error": art.get("error")}
        if "data" in art:
            entry["image"] = _data_url(art["mime"], art["data"])
            entry["layout"] = art["layout"]
            entry["warnings"] = art.get("warnings", [])
        entries.append(entry)

    return templates.TemplateResponse(
        request,
        "result.html",
        {
            "book_id": book_id,
            "about": found.about,
            "portrait": _data_url(*found.reference),
            "cover": entries[0],
            "pages": entries[1:],
            "complete": all("data" in art for art in found.art),
            "edit_max": EDIT_MAX,
            "pdf_filename": PDF_FILENAME,
        },
    )


@app.post("/book/{book_id}/page/{number}/redo")
async def redo_page(book_id: str, number: int):
    """Redraw one page (0 = the cover) from scratch, from the same reference."""
    found = _get_book(book_id)
    _get_art(found, number)
    found.art[number] = await _render(found, _specs()[number])
    found.pdf = None
    return RedirectResponse(f"/book/{book_id}#page-{number}", status_code=303)


@app.post("/book/{book_id}/page/{number}/edit")
async def edit_page(book_id: str, number: int, instruction: str = Form(...)):
    """Change one thing on a finished page (0 = the cover), keeping the rest."""
    found = _get_book(book_id)
    art = _get_art(found, number)
    instruction = instruction.strip()[:EDIT_MAX]
    if "data" in art and instruction:
        try:
            mime, data = await asyncio.to_thread(
                imagegen.edit_page,
                art["data"],
                found.reference[1],
                found.photo,
                found.style,
                instruction,
            )
            found.art[number] = await _finished(found, _specs()[number], mime, data)
            found.pdf = None
        except Exception as exc:
            found.art[number] = {**art, "error": f"Edit failed: {exc}"}
    return RedirectResponse(f"/book/{book_id}#page-{number}", status_code=303)


@app.get("/book/{book_id}/pdf")
def download_pdf(book_id: str):
    found = _get_book(book_id)
    if not all("data" in art for art in found.art):
        raise HTTPException(409, "Some pages are missing. Redo them before downloading.")

    if found.pdf is None:
        found.pdf = book.build_pdf(
            [(spec, art["data"], art["layout"]) for spec, art in zip(_specs(), found.art)],
            found.about,
            found.reference[1],
        )
    return Response(
        found.pdf,
        media_type="application/pdf",
        headers={"Content-Disposition": f'attachment; filename="{PDF_FILENAME}"'},
    )
