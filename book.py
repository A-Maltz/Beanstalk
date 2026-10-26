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


# ---------- Text placement ----------
#
# A text block is a list of runs: (text, font size, fill color). It sits in
# the top or bottom band of the page, MARGIN in from that edge. The page's
# storyboard says which band it prefers; layout() moves it to the other band
# if the preferred one would cover a face, and asks for a backing panel when
# neither band is clear. The web viewer uses the same layout, so both match.

PANEL_PAD = 14


def _runs(spec: Page, name: str) -> list[tuple[str, float, Color]]:
    if spec.number == 0:
        return [(TITLE, 64, INK), (f"starring {name}", 34, GREEN)]
    return [(spec.text, STORY_SIZE, CREAM if spec.dark else INK)]


def _wrap_width(spec: Page) -> float:
    return PAGE_W * (0.8 if spec.number == 0 else 0.78)


def _block(spec: Page, name: str) -> tuple[list[tuple[list[str], float, Color]], float, float]:
    """Wrapped runs, plus the block's width and height in points."""
    wrapped, width, height = [], 0.0, 0.0
    for text, size, color in _runs(spec, name):
        lines = _balanced_lines(text, size, _wrap_width(spec))
        wrapped.append((lines, size, color))
        width = max([width] + [pdfmetrics.stringWidth(line, FONT, size) for line in lines])
        height += size * 1.2 * len(lines)
    return wrapped, width, height


def text_box(spec: Page, name: str, zone: str) -> tuple[float, float, float, float]:
    """Where the text block lands, as (top, left, bottom, right) fractions of
    the page measured from its top-left corner (the same frame as faces)."""
    _, width, height = _block(spec, name)
    top = MARGIN if zone == "top" else PAGE_H - MARGIN - height
    left = (PAGE_W - width) / 2
    return top / PAGE_H, left / PAGE_W, (top + height) / PAGE_H, (left + width) / PAGE_W


def _overlap(box, faces) -> float:
    """Total area of faces (padded a little) that falls inside box."""
    top, left, bottom, right = box
    area = 0.0
    for f_top, f_left, f_bottom, f_right in faces:
        pad_y, pad_x = 0.02, 0.015
        h = min(bottom, f_bottom + pad_y) - max(top, f_top - pad_y)
        w = min(right, f_right + pad_x) - max(left, f_left - pad_x)
        if h > 0 and w > 0:
            area += h * w
    return area


def layout(spec: Page, name: str, faces) -> dict:
    """Pick the band for this page's text: the storyboard's choice if it's
    clear of faces, else the other band if that's clear, else whichever
    covers less, on a backing panel so it stays readable."""
    preferred = spec.text_zone
    other = "bottom" if preferred == "top" else "top"
    overlaps = {zone: _overlap(text_box(spec, name, zone), faces) for zone in (preferred, other)}
    if overlaps[preferred] == 0:
        return {"zone": preferred, "panel": False}
    if overlaps[other] == 0:
        return {"zone": other, "panel": False}
    return {"zone": min(overlaps, key=overlaps.get), "panel": True}


def _text_page(c: canvas.Canvas, spec: Page, name: str, art: bytes, placement: dict):
    _draw_cover(c, _image(art), 0, 0, PAGE_W, PAGE_H)

    wrapped, width, height = _block(spec, name)
    top, _, _, _ = text_box(spec, name, placement["zone"])
    y_top = PAGE_H - top * PAGE_H  # reportlab measures up from the bottom

    dark = spec.dark and spec.number != 0
    if placement["panel"]:
        c.saveState()
        c.setFillColor(INK if dark else CREAM)
        c.setFillAlpha(0.72 if dark else 0.82)
        c.roundRect(
            (PAGE_W - width) / 2 - PANEL_PAD * 1.5, y_top - height - PANEL_PAD,
            width + PANEL_PAD * 3, height + PANEL_PAD * 2, 18, stroke=0, fill=1,
        )
        c.restoreState()

    # Each line's baseline sits one font size below the top of its line box.
    y = y_top
    for lines, size, color in wrapped:
        outline = INK if color == CREAM else CREAM
        _outlined_lines(c, lines, PAGE_W / 2, y - size, color, outline, size=size)
        y -= size * 1.2 * len(lines)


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
    pages: list[tuple[Page, bytes, dict]], about: dict, portrait: bytes
) -> bytes:
    """pages: (spec, art bytes, layout()) for the cover then each story page."""
    out = BytesIO()
    c = canvas.Canvas(out, pagesize=(PAGE_W, PAGE_H))
    c.setTitle(f"{TITLE}, starring {about['name']}")

    for spec, art, placement in pages:
        _text_page(c, spec, about["name"], art, placement)
        c.showPage()

    _about_page(c, about, portrait)
    c.showPage()
    c.save()
    return out.getvalue()
