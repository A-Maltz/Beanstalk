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
from story import DEFAULT_STYLE, STYLES, pages_to_build

app = FastAPI()
app.mount("/static", StaticFiles(directory="static"), name="static")
templates = Jinja2Templates(directory="templates")
# Appended to the stylesheet URL so browsers fetch the new CSS after a deploy
# instead of reusing a cached copy.
templates.env.globals["static_version"] = int(Path("static/style.css").stat().st_mtime)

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

# Finished books live in memory, newest last, until they're pushed out.
MAX_BOOKS = 10


@dataclass
class Book:
    about: dict
    style: str  # The style string, sent unchanged on every call for this book.
    photo: bytes  # The upload, upright and downscaled, kept for the face.
    reference: tuple[str, bytes]
    # One entry per storyboard page: {"mime", "data"} or {"error"}.
    pages: list[dict] = field(default_factory=list)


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


def _get_page(found: Book, number: int) -> dict:
    if not 1 <= number <= len(found.pages):
        raise HTTPException(404, "No such page.")
    return found.pages[number - 1]


def _shrink_photo(photo_bytes: bytes) -> bytes:
    out = BytesIO()
    imagegen.load_image(photo_bytes).save(out, "JPEG", quality=90)
    return out.getvalue()


async def _render(found: Book, page) -> dict:
    try:
        mime, data = await asyncio.to_thread(
            imagegen.render_page, found.reference[1], found.photo, page, found.style
        )
        return {"mime": mime, "data": data}
    except Exception as exc:
        return {"error": str(exc)}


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
    # Every page is drawn from the same reference, so they can run at once.
    found.pages = list(await asyncio.gather(*(_render(found, page) for page in pages_to_build())))

    book_id = uuid.uuid4().hex
    BOOKS[book_id] = found
    while len(BOOKS) > MAX_BOOKS:
        BOOKS.popitem(last=False)

    return RedirectResponse(f"/book/{book_id}", status_code=303)


@app.get("/book/{book_id}", response_class=HTMLResponse)
def show_book(request: Request, book_id: str):
    found = _get_book(book_id)
    pages = []
    for page, art in zip(pages_to_build(), found.pages):
        entry = {"page": page, "error": art.get("error")}
        if "data" in art:
            entry["image"] = _data_url(art["mime"], art["data"])
        pages.append(entry)

    return templates.TemplateResponse(
        request,
        "result.html",
        {
            "book_id": book_id,
            "about": found.about,
            "portrait": _data_url(*found.reference),
            "pages": pages,
            "complete": all("data" in art for art in found.pages),
            "edit_max": EDIT_MAX,
        },
    )


@app.post("/book/{book_id}/page/{number}/redo")
async def redo_page(book_id: str, number: int):
    """Redraw one page from scratch, from the same reference image."""
    found = _get_book(book_id)
    _get_page(found, number)
    found.pages[number - 1] = await _render(found, pages_to_build()[number - 1])
    return RedirectResponse(f"/book/{book_id}#page-{number}", status_code=303)


@app.post("/book/{book_id}/page/{number}/edit")
async def edit_page(book_id: str, number: int, instruction: str = Form(...)):
    """Change one thing on a finished page, keeping the rest of it."""
    found = _get_book(book_id)
    art = _get_page(found, number)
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
            found.pages[number - 1] = {"mime": mime, "data": data}
        except Exception as exc:
            found.pages[number - 1] = {**art, "error": f"Edit failed: {exc}"}
    return RedirectResponse(f"/book/{book_id}#page-{number}", status_code=303)


@app.get("/book/{book_id}/pdf")
def download_pdf(book_id: str):
    found = _get_book(book_id)
    if not all("data" in art for art in found.pages):
        raise HTTPException(409, "Some pages are missing. Redo them before downloading.")

    pdf = book.build_pdf(
        [(page, art["data"]) for page, art in zip(pages_to_build(), found.pages)],
        found.about,
        found.reference[1],
    )
    return Response(
        pdf,
        media_type="application/pdf",
        headers={"Content-Disposition": f'attachment; filename="{PDF_FILENAME}"'},
    )
