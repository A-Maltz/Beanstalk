"""
Lays the generated art out as a PDF picture book.

The story text is drawn here, in a real font, on top of the art - never by
the image model, which garbles lettering. Each page's art is drawn
full-bleed (scaled to cover the page, cropped if the aspect ratio differs).
The first page is the cover (generated art plus the title drawn here) and
the last page is About Me, built from the uploader's form answers.
"""

from io import BytesIO
from pathlib import Path

from PIL import Image
from reportlab.lib.colors import Color
from reportlab.lib.units import inch
from reportlab.lib.utils import ImageReader, simpleSplit
from reportlab.pdfbase import pdfmetrics
from reportlab.pdfbase.ttfonts import TTFont
from reportlab.pdfgen import canvas

from story import TITLE, Page

FONT = "Fredoka"
pdfmetrics.registerFont(TTFont(FONT, str(Path(__file__).parent / "static/fonts/Fredoka-SemiBold.ttf")))

# 4:3 landscape, matching the aspect ratio the pages are generated at.
PAGE_W, PAGE_H = 11 * inch, 8.25 * inch
MARGIN = 0.6 * inch

INK = Color(0.17, 0.16, 0.14)
CREAM = Color(1, 0.98, 0.93)
GREEN = Color(0.18, 0.54, 0.29)
MUTED = Color(0.44, 0.42, 0.36)

STORY_SIZE = 34
STORY_LEADING = STORY_SIZE * 1.2


def _image(data: bytes) -> ImageReader:
    # Re-encoded as JPEG, which reportlab copies into the PDF as-is: a
    # smaller file and a faster build than compressing raw pixels.
    jpeg = BytesIO()
    Image.open(BytesIO(data)).convert("RGB").save(jpeg, "JPEG", quality=92)
    jpeg.seek(0)
    return ImageReader(jpeg)


def _draw_cover(c: canvas.Canvas, img: ImageReader, x, y, w, h):
    """Draw img scaled to fill the box (x, y, w, h), cropping the overflow."""
    iw, ih = img.getSize()
    scale = max(w / iw, h / ih)
    dw, dh = iw * scale, ih * scale
    c.saveState()
    clip = c.beginPath()
    clip.rect(x, y, w, h)
    c.clipPath(clip, stroke=0, fill=0)
    c.drawImage(img, x + (w - dw) / 2, y + (h - dh) / 2, dw, dh)
    c.restoreState()


def _draw_contain(c: canvas.Canvas, img: ImageReader, x, y, w, h, radius=0):
    """Draw img as large as fits inside the box (x, y, w, h), uncropped and
    centered, with optionally rounded corners."""
    iw, ih = img.getSize()
    scale = min(w / iw, h / ih)
    dw, dh = iw * scale, ih * scale
    dx, dy = x + (w - dw) / 2, y + (h - dh) / 2
    c.saveState()
    clip = c.beginPath()
    clip.roundRect(dx, dy, dw, dh, radius)
    c.clipPath(clip, stroke=0, fill=0)
    c.drawImage(img, dx, dy, dw, dh)
    c.restoreState()


def _balanced_lines(text: str, size: float, max_width: float) -> list[str]:
    """Wrap text, then narrow the box as far as possible without adding a
    line, so the lines come out even instead of leaving one orphan word."""
    lines = simpleSplit(text, FONT, size, max_width)
    width = max_width
    while width > max_width * 0.4:
        narrower = simpleSplit(text, FONT, size, width - 10)
        if len(narrower) > len(lines):
            break
        width -= 10
    return simpleSplit(text, FONT, size, width)


def _outlined_lines(
    c: canvas.Canvas, lines, center_x, top_y, fill, outline, size=STORY_SIZE
):
    """Centered text with a thick outline behind it so it reads on any art."""
    leading = size * 1.2
    for render_mode, color in ((1, outline), (0, fill)):
        c.saveState()
        c.setLineJoin(1)
        c.setLineWidth(size * 0.24)
        c.setStrokeColor(color)
        c.setFillColor(color)
        y = top_y
        for line in lines:
            text = c.beginText()
            text.setFont(FONT, size)
            text.setTextRenderMode(render_mode)
            text.setTextOrigin(center_x - c.stringWidth(line, FONT, size) / 2, y)
            text.textLine(line)
            c.drawText(text)
            y -= leading
        c.restoreState()


def _story_page(c: canvas.Canvas, page: Page, art: bytes):
    _draw_cover(c, _image(art), 0, 0, PAGE_W, PAGE_H)

    lines = _balanced_lines(page.text, STORY_SIZE, PAGE_W * 0.78)
    block_h = STORY_LEADING * len(lines)
    if page.text_zone == "top":
        top_y = PAGE_H - MARGIN - STORY_SIZE
    else:
        top_y = MARGIN + block_h - STORY_SIZE

    fill, outline = (CREAM, INK) if page.dark else (INK, CREAM)
    _outlined_lines(c, lines, PAGE_W / 2, top_y, fill, outline)


def _cover_page(c: canvas.Canvas, art: bytes, name: str):
    _draw_cover(c, _image(art), 0, 0, PAGE_W, PAGE_H)

    title_size, star_size = 64, 34
    title = _balanced_lines(TITLE, title_size, PAGE_W * 0.8)
    top_y = PAGE_H - MARGIN - title_size
    _outlined_lines(c, title, PAGE_W / 2, top_y, INK, CREAM, size=title_size)

    star_y = top_y - title_size * 1.2 * len(title) - star_size * 0.3
    star = _balanced_lines(f"starring {name}", star_size, PAGE_W * 0.8)
    _outlined_lines(c, star, PAGE_W / 2, star_y, GREEN, CREAM, size=star_size)


def _about_page(c: canvas.Canvas, about: dict, portrait: bytes):
    c.setFillColor(CREAM)
    c.rect(0, 0, PAGE_W, PAGE_H, stroke=0, fill=1)

    # Portrait on the left, whole (it's a full-body image - cropping it to
    # fill the box would cut off arms or feet).
    frame_w, frame_h = PAGE_W * 0.38, PAGE_H - 2 * MARGIN
    _draw_contain(c, _image(portrait), MARGIN, MARGIN, frame_w, frame_h, radius=24)

    x = MARGIN * 2 + frame_w
    width = PAGE_W - x - MARGIN
    y = PAGE_H - MARGIN - 28

    c.setFillColor(GREEN)
    c.setFont(FONT, 28)
    c.drawString(x, y, "About Me")
    y -= 64

    c.setFillColor(INK)
    name_size = 52
    for line in simpleSplit(about["name"], FONT, name_size, width):
        c.setFont(FONT, name_size)
        c.drawString(x, y, line)
        y -= name_size * 1.1
    y -= 18

    for label, value in (
        ("Age", about.get("age")),
        ("Favorite things", about.get("favorites")),
        ("All about me", about.get("about")),
    ):
        if not value:
            continue
        c.setFillColor(MUTED)
        c.setFont(FONT, 14)
        c.drawString(x, y, label.upper())
        y -= 26
        c.setFillColor(INK)
        c.setFont(FONT, 20)
        for line in simpleSplit(value, FONT, 20, width):
            c.drawString(x, y, line)
            y -= 26
        y -= 18


def build_pdf(
    cover: bytes, pages: list[tuple[Page, bytes]], about: dict, portrait: bytes
) -> bytes:
    """cover: cover art bytes. pages: (storyboard page, art bytes) in order."""
    out = BytesIO()
    c = canvas.Canvas(out, pagesize=(PAGE_W, PAGE_H))
    c.setTitle(f"{TITLE}, starring {about['name']}")

    _cover_page(c, cover, about["name"])
    c.showPage()

    for page, art in pages:
        _story_page(c, page, art)
        c.showPage()

    _about_page(c, about, portrait)
    c.showPage()
    c.save()
    return out.getvalue()
