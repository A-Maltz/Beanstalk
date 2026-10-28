import asyncio
import base64
import uuid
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


async def _finished(found: Book, spec, mime: str, data: bytes) -> dict:
    """A drawn page plus where its text goes (placed clear of any faces) and,
    on pages the story gives a bean count, how many beans were drawn."""
    try:
        seen = await asyncio.to_thread(imagegen.inspect_page, data)
    except Exception:
        # Couldn't tell: fall back to the storyboard's text band, no bean check.
        seen = {"faces": [], "beans": None}
    art = {"mime": mime, "data": data, "layout": book.layout(spec, found.about["name"], seen["faces"])}
    # Flagged rather than fixed automatically: an edit costs another image
    # call and, tested, didn't reliably bring the count down.
    if spec.beans and seen["beans"] is not None and seen["beans"] != spec.beans:
        art["bean_warning"] = (
            f"This picture seems to show {seen['beans']} beans, but the story says "
            f"{spec.beans}. Redraw the page to try again."
        )
    return art


async def _render(found: Book, spec, delay: float = 0) -> dict:
    await asyncio.sleep(delay)
    try:
        mime, data = await asyncio.to_thread(
            imagegen.render_page, found.reference[1], found.photo, spec, found.style
        )
    except Exception as exc:
        return {"error": str(exc)}
    return await _finished(found, spec, mime, data)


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
            entry["bean_warning"] = art.get("bean_warning")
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
