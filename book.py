"""
Lays a finished book out as a PDF: a designed cover, the copyright page,
the 20 template pages, and the About Me back cover. Also the two print
files Lulu needs (interior with bleed, and a wraparound cover).

Each story page is drawn from its layout plan (layout.place()): the art in
its box, then the text exactly where the plan put it - on the art where it
was found to be clear of faces and focus objects, or on its own paper area.
The web reader draws from the same plan, so the two match.

The story text is set here, in a real font, never by the image model. The
cover isn't generated art: it's drawn here around the child's character
reference, so it costs no image call.
"""

import os
from datetime import datetime, timezone
from io import BytesIO

from PIL import Image
from reportlab import rl_config
from reportlab.lib.colors import Color
from reportlab.lib.utils import ImageReader, simpleSplit
from reportlab.pdfgen import canvas

# Store pictures as raw binary, not ASCII85 text. Without reportlab's C
# accelerator the ASCII85 step runs in pure Python and took 4 of the 4.5s it
# takes to bind a book; it also made the file a quarter bigger.
rl_config.useA85 = 0

from layout import FONT, LEADING, PAGE_H, PAGE_W, wrap
from stories import Story

MARGIN = 0.6 * 72

INK = Color(0.17, 0.16, 0.14)
CREAM = Color(1, 0.98, 0.93)
PAPER = Color(0.995, 0.975, 0.93)
GREEN = Color(0.18, 0.54, 0.29)
RED = Color(0.72, 0.16, 0.14)
MUTED = Color(0.44, 0.42, 0.36)


def _image(data: bytes) -> ImageReader:
    """JPEG goes in as-is (reportlab copies it straight into the PDF, which
    is fast); anything else is converted to JPEG first."""
    if data[:3] == b"\xff\xd8\xff":
        return ImageReader(BytesIO(data))
    jpeg = BytesIO()
    Image.open(BytesIO(data)).convert("RGB").save(jpeg, "JPEG", quality=90)
    jpeg.seek(0)
    return ImageReader(jpeg)


def _draw_cover(c: canvas.Canvas, img: ImageReader, x, y, w, h):
    """Draw img scaled to fill the box, cropping the overflow."""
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
    """Draw img as large as fits inside the box, uncropped and centered."""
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


def _outlined(c: canvas.Canvas, lines, center_x, top_y, fill, outline, size):
    """Centered lines with a thick outline behind them, readable on art.
    top_y is the top of the block; reportlab measures up from the bottom."""
    leading = size * LEADING
    for render_mode, color in ((1, outline), (0, fill)):
        if color is None:
            continue
        c.saveState()
        c.setLineJoin(1)
        c.setLineWidth(size * 0.22)
        c.setStrokeColor(color)
        c.setFillColor(color)
        y = top_y - size
        for line in lines:
            text = c.beginText()
            text.setFont(FONT, size)
            text.setTextRenderMode(render_mode)
            text.setTextOrigin(center_x - c.stringWidth(line, FONT, size) / 2, y)
            text.textLine(line)
            c.drawText(text)
            y -= leading
        c.restoreState()


def _story_page(c: canvas.Canvas, art: bytes, plan: dict, W=PAGE_W, H=PAGE_H):
    c.setFillColor(PAPER)
    c.rect(0, 0, W, H, stroke=0, fill=1)

    ax, ay, aw, ah = plan["art"]
    if plan["mode"] == "band" and aw < 1:  # shrunk to clear the text: never crop
        _draw_contain(c, _image(art), ax * W, H - (ay + ah) * H, aw * W, ah * H)
    else:
        _draw_cover(c, _image(art), ax * W, H - (ay + ah) * H, aw * W, ah * H)

    bx, by, bw, bh = plan["box"]
    x, top, w, h = bx * W, H - by * H, bw * W, bh * H
    size = plan["size"]
    on_art = plan["mode"] == "overlay"
    dark_text = plan["color"] == "ink"
    if on_art and plan.get("backing"):
        c.saveState()
        c.setFillColor(CREAM if dark_text else INK)
        c.setFillAlpha(0.78)
        c.roundRect(x, top - h, w, h, 16, stroke=0, fill=1)
        c.restoreState()
    pad = (h - len(plan["lines"]) * size * LEADING) / 2 if on_art else 0
    fill = INK if dark_text else CREAM
    outline = (CREAM if dark_text else INK) if on_art else None
    _outlined(c, plan["lines"], x + w / 2, top - pad, fill, outline, size)


# ---------- Cover ----------

SKY_TOP = Color(0.75, 0.9, 1)
SKY_BOTTOM = Color(0.94, 0.98, 0.91)
SUN = Color(1, 0.79, 0.29)
HILL = Color(0.62, 0.83, 0.62)
HILL_FAR = Color(0.74, 0.89, 0.72)
STALK = Color(0.2, 0.58, 0.3)
LEAF = Color(0.29, 0.69, 0.36)
PINE = Color(0.16, 0.42, 0.27)
PINE_FAR = Color(0.36, 0.6, 0.45)
TRUNK = Color(0.42, 0.29, 0.2)


def _leaf(c, x, y, size, angle):
    c.saveState()
    c.translate(x, y)
    c.rotate(angle)
    c.setFillColor(LEAF)
    path = c.beginPath()
    path.moveTo(0, 0)
    path.curveTo(size * 0.3, size * 0.45, size * 0.75, size * 0.45, size, 0)
    path.curveTo(size * 0.75, -size * 0.45, size * 0.3, -size * 0.45, 0, 0)
    c.drawPath(path, stroke=0, fill=1)
    c.restoreState()


def _bezier(points, t):
    (x0, y0), (x1, y1), (x2, y2), (x3, y3) = points
    u = 1 - t
    return (u**3 * x0 + 3 * u * u * t * x1 + 3 * u * t * t * x2 + t**3 * x3,
            u**3 * y0 + 3 * u * u * t * y1 + 3 * u * t * t * y2 + t**3 * y3)


def _beanstalk(c, W, H):
    stem_x = W * 0.5
    points = [(stem_x, H * 0.1), (stem_x - 60, H * 0.35), (stem_x + 70, H * 0.6), (stem_x - 10, H * 1.02)]
    c.saveState()
    c.setStrokeColor(STALK)
    c.setLineCap(1)
    c.setLineWidth(16)
    stem = c.beginPath()
    stem.moveTo(*points[0])
    stem.curveTo(*points[1], *points[2], *points[3])
    c.drawPath(stem, stroke=1, fill=0)
    c.restoreState()
    for i, t in enumerate((0.16, 0.3, 0.44, 0.58, 0.72, 0.86)):
        x, y = _bezier(points, t)
        _leaf(c, x, y, 60 - i * 4, 20 if i % 2 else 160)


def _pine(c, x, base, height, color):
    c.setFillColor(TRUNK)
    c.rect(x - height * 0.03, base, height * 0.06, height * 0.15, stroke=0, fill=1)
    c.setFillColor(color)
    for i in range(3):
        y0 = base + height * (0.12 + i * 0.22)
        half = height * (0.32 - i * 0.07)
        path = c.beginPath()
        path.moveTo(x - half, y0)
        path.lineTo(x + half, y0)
        path.lineTo(x, y0 + height * 0.42)
        path.close()
        c.drawPath(path, stroke=0, fill=1)


def _forest(c, W, H):
    for x, h, color in ((0.44, 230, PINE_FAR), (0.56, 260, PINE_FAR), (0.5, 330, PINE), (0.04, 210, PINE_FAR), (0.97, 240, PINE)):
        _pine(c, W * x, H * 0.12, h, color)


def _cover_page(c, story: Story, name: str, portrait: bytes, W=PAGE_W, H=PAGE_H):
    """A designed cover: no generated art, just shapes, the title and the
    child's character reference in a frame."""
    c.linearGradient(0, H, 0, 0, (SKY_TOP, SKY_BOTTOM), extend=True)
    c.setFillColor(SUN)
    c.circle(W * 0.94, H * 0.92, 44, stroke=0, fill=1)
    for color, base, rise in ((HILL_FAR, 0.2, 0.1), (HILL, 0.12, 0.08)):
        c.setFillColor(color)
        path = c.beginPath()
        path.moveTo(0, 0)
        path.lineTo(0, H * base)
        path.curveTo(W * 0.3, H * (base + rise), W * 0.6, H * (base - rise * 0.6),
                     W, H * (base + rise * 0.5))
        path.lineTo(W, 0)
        path.close()
        c.drawPath(path, stroke=0, fill=1)
    (_beanstalk if story.key == "jack" else _forest)(c, W, H)

    text_x, text_w = MARGIN * 0.8, W * 0.36
    y = H - MARGIN - 20
    accent = GREEN if story.key == "jack" else RED
    for text, size, color in ((story.title, 54, INK), (f"starring {name}", 32, accent)):
        lines = wrap(text, size, text_w)
        _outlined(c, lines, text_x + text_w / 2, y, color, CREAM, size)
        y -= size * LEADING * len(lines) + 14

    img = _image(portrait)
    iw, ih = img.getSize()
    box_w, box_h = W * 0.34, H * 0.68
    scale = min(box_w / iw, box_h / ih)
    w, h = iw * scale, ih * scale
    x, y = W * 0.76 - w / 2, H * 0.12
    c.setFillColor(CREAM)
    c.roundRect(x - 10, y - 10, w + 20, h + 20, 26, stroke=0, fill=1)
    _draw_contain(c, img, x, y, w, h, radius=18)


# ---------- About Me ----------


def _about_page(c, about: dict, portrait: bytes, W=PAGE_W, H=PAGE_H):
    c.setFillColor(PAPER)
    c.rect(0, 0, W, H, stroke=0, fill=1)
    frame_w, frame_h = W * 0.38, H - 2 * MARGIN
    _draw_contain(c, _image(portrait), MARGIN, MARGIN, frame_w, frame_h, radius=24)

    x = MARGIN * 2 + frame_w
    width = W - x - MARGIN
    y = H - MARGIN - 28
    c.setFillColor(GREEN)
    c.setFont(FONT, 28)
    c.drawString(x, y, "About Me")
    y -= 64
    c.setFillColor(INK)
    for line in simpleSplit(about["name"], FONT, 52, width):
        c.setFont(FONT, 52)
        c.drawString(x, y, line)
        y -= 52 * 1.1
    y -= 18
    for label, value in (("Age", about.get("age")), ("Favorite things", about.get("favorites")),
                         ("All about me", about.get("about"))):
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


# ---------- Copyright and end pages ----------

PUBLISHER = os.environ.get("PUBLISHER", "Beanstalk Books")
PUBLISHER_SITE = os.environ.get("PUBLISHER_SITE", "beanstalk.allotify.dev")
SOURCES = {
    "jack": "Adapted from the traditional English fairy tale \"Jack and the Beanstalk\", which is in the public domain.",
    "red": "Adapted from the traditional European folk tale \"Little Red Riding Hood\", which is in the public domain.",
}


def _centered_lines(c, lines, W, y, size, color, leading=1.45):
    c.setFillColor(color)
    c.setFont(FONT, size)
    for line in lines:
        c.drawCentredString(W / 2, y, line)
        y -= size * leading
    return y


def copyright_lines(story: Story, about: dict, made: datetime) -> list[str]:
    """The copyright page's notice, shared by the PDF and the web reader."""
    return [line for line in [
        f"Text and illustrations copyright © {made.year} {PUBLISHER}. All rights reserved.",
        "No part of this book may be reproduced without written permission from the publisher.",
        SOURCES.get(story.key, ""),
        "Illustrations were made with AI from a photo supplied by the reader, then checked and laid out by the publisher.",
        f"Published by {PUBLISHER} · {PUBLISHER_SITE}",
        f"First edition, made for {about['name']} on {made:%B} {made.day}, {made.year}.",
    ] if line]


def _copyright_page(c, story: Story, about: dict, made: datetime, W=PAGE_W, H=PAGE_H):
    """The first page inside the book: who published it and the notice."""
    c.setFillColor(PAPER)
    c.rect(0, 0, W, H, stroke=0, fill=1)
    width = W * 0.6
    y = H * 0.62
    y = _centered_lines(c, wrap(f"{story.title}, starring {about['name']}", 22, width), W, y, 22, INK, 1.3)
    y -= 18
    for text in copyright_lines(story, about, made):
        y = _centered_lines(c, simpleSplit(text, FONT, 11, width), W, y, 11, MUTED) - 8


def _end_page(c, W=PAGE_W, H=PAGE_H):
    c.setFillColor(PAPER)
    c.rect(0, 0, W, H, stroke=0, fill=1)
    _centered_lines(c, ["The End"], W, H / 2 - 10, 48, GREEN)


def _drawing_page(c, W=PAGE_W, H=PAGE_H):
    """Filler for print page counts: a framed space to draw in."""
    c.setFillColor(PAPER)
    c.rect(0, 0, W, H, stroke=0, fill=1)
    _centered_lines(c, ["Draw your own adventure"], W, H - MARGIN - 30, 22, MUTED)
    c.setStrokeColor(MUTED)
    c.setDash(6, 6)
    c.roundRect(MARGIN + 20, MARGIN + 20, W - 2 * MARGIN - 40, H - 2 * MARGIN - 90, 18, stroke=1, fill=0)


# ---------- The books ----------


def build_pdf(story: Story, pages: list[tuple[bytes, dict]], about: dict, portrait: bytes,
              made: datetime | None = None) -> bytes:
    """The download: cover, copyright page, story pages 1-20 (so the story
    starts on the first page after the copyright page), About Me on the back.
    pages: (art bytes, layout plan) for story pages 1-20, in order."""
    made = made or datetime.now(timezone.utc)
    out = BytesIO()
    c = canvas.Canvas(out, pagesize=(PAGE_W, PAGE_H))
    c.setTitle(f"{story.title}, starring {about['name']}")
    c.setAuthor(PUBLISHER)
    _cover_page(c, story, about["name"], portrait)
    c.showPage()
    _copyright_page(c, story, about, made)
    c.showPage()
    for art, plan in pages:
        _story_page(c, art, plan)
        c.showPage()
    _about_page(c, about, portrait)
    c.showPage()
    c.save()
    return out.getvalue()


# Print files for Lulu. The trim is 11 x 8.5 in landscape; files carry a
# 0.125 in bleed on every side, so an interior page is 11.25 x 8.75 in.
BLEED = 0.125 * 72
PRINT_W, PRINT_H = 11 * 72 + 2 * BLEED, 8.5 * 72 + 2 * BLEED


def print_page_count(minimum: int, multiple: int) -> int:
    """Copyright + 20 story pages + The End, padded up to what the binding needs."""
    n = max(22, minimum)
    return n + (-n) % multiple


def build_print_interior(story: Story, pages: list[tuple[bytes, dict]], about: dict,
                         made: datetime, page_count: int) -> bytes:
    """Interior for printing: copyright page first (page 1, a right-hand
    page), the story from page 2, The End, then drawing pages to make up the
    count the binding needs. The covers are a separate file."""
    out = BytesIO()
    c = canvas.Canvas(out, pagesize=(PRINT_W, PRINT_H))
    c.setTitle(f"{story.title}, starring {about['name']} (interior)")
    _copyright_page(c, story, about, made, PRINT_W, PRINT_H)
    c.showPage()
    for art, plan in pages:
        _story_page(c, art, plan, PRINT_W, PRINT_H)
        c.showPage()
    _end_page(c, PRINT_W, PRINT_H)
    c.showPage()
    for _ in range(page_count - 22):
        _drawing_page(c, PRINT_W, PRINT_H)
        c.showPage()
    c.save()
    return out.getvalue()


def build_print_cover(story: Story, about: dict, portrait: bytes, width: float, height: float) -> bytes:
    """One sheet wrapped around the book: back cover (About Me) on the left,
    the spine in the middle, the front cover on the right. width and height
    come from Lulu's cover-dimensions call and include the bleed."""
    out = BytesIO()
    c = canvas.Canvas(out, pagesize=(width, height))
    c.setTitle(f"{story.title}, starring {about['name']} (cover)")
    panel = PRINT_W - BLEED  # one cover face plus its outer bleed
    spine = max(0.0, width - 2 * panel)
    c.saveState()
    _about_page(c, about, portrait, panel, height)
    c.restoreState()
    if spine:
        c.setFillColor(GREEN if story.key == "jack" else RED)
        c.rect(panel, 0, spine, height, stroke=0, fill=1)
        if spine >= 18:
            c.saveState()
            c.translate(panel + spine / 2, height / 2)
            c.rotate(-90)
            c.setFillColor(CREAM)
            c.setFont(FONT, min(12, spine * 0.55))
            c.drawCentredString(0, -min(12, spine * 0.55) / 3, f"{story.title}, starring {about['name']}")
            c.restoreState()
    c.saveState()
    c.translate(panel + spine, 0)
    clip = c.beginPath()
    clip.rect(0, 0, width - panel - spine, height)
    c.clipPath(clip, stroke=0, fill=0)
    _cover_page(c, story, about["name"], portrait, width - panel - spine, height)
    c.restoreState()
    c.showPage()
    c.save()
    return out.getvalue()
