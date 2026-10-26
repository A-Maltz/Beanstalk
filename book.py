"""
Lays the generated art out as a PDF picture book.

The story text is drawn here, in a real font, on top of the art - never by
the image model, which garbles lettering. Each page's art is drawn
full-bleed (scaled to cover the page, cropped if the aspect ratio differs).
The last page is About Me, built from the uploader's form answers.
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

from story import Page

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
    return ImageReader(Image.open(BytesIO(data)).convert("RGB"))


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


def _outlined_lines(c: canvas.Canvas, lines, center_x, top_y, fill, outline):
    """Centered text with a thick outline behind it so it reads on any art."""
    for render_mode, color in ((1, outline), (0, fill)):
        c.saveState()
        c.setLineJoin(1)
        c.setLineWidth(STORY_SIZE * 0.24)
        c.setStrokeColor(color)
        c.setFillColor(color)
        y = top_y
        for line in lines:
            text = c.beginText()
            text.setFont(FONT, STORY_SIZE)
            text.setTextRenderMode(render_mode)
            text.setTextOrigin(center_x - c.stringWidth(line, FONT, STORY_SIZE) / 2, y)
            text.textLine(line)
            c.drawText(text)
            y -= STORY_LEADING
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


def _about_page(c: canvas.Canvas, about: dict, portrait: bytes):
    c.setFillColor(CREAM)
    c.rect(0, 0, PAGE_W, PAGE_H, stroke=0, fill=1)

    # Portrait on the left, in a rounded frame.
    frame_w, frame_h = PAGE_W * 0.38, PAGE_H - 2 * MARGIN
    c.saveState()
    clip = c.beginPath()
    clip.roundRect(MARGIN, MARGIN, frame_w, frame_h, 24)
    c.clipPath(clip, stroke=0, fill=0)
    _draw_cover(c, _image(portrait), MARGIN, MARGIN, frame_w, frame_h)
    c.restoreState()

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


def build_pdf(pages: list[tuple[Page, bytes]], about: dict, portrait: bytes) -> bytes:
    """pages: (storyboard page, art bytes) in reading order."""
    out = BytesIO()
    c = canvas.Canvas(out, pagesize=(PAGE_W, PAGE_H))
    c.setTitle(f"Jack and the Beanstalk, starring {about['name']}")

    for page, art in pages:
        _story_page(c, page, art)
        c.showPage()

    _about_page(c, about, portrait)
    c.showPage()
    c.save()
    return out.getvalue()
