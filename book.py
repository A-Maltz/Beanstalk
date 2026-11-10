"""
Lays a finished book out as a PDF: a designed cover, the 20 template pages,
and the About Me back page.

Each story page is drawn from its layout plan (layout.place()): the art in
its box, then the text exactly where the plan put it - on the art where it
was found to be clear of faces and focus objects, or on its own paper area.
The web reader draws from the same plan, so the two match.

The story text is set here, in a real font, never by the image model. The
cover isn't generated art: it's drawn here around the child's character
reference, so it costs no image call.
"""

from io import BytesIO

from PIL import Image
from reportlab.lib.colors import Color
from reportlab.lib.utils import ImageReader, simpleSplit
from reportlab.pdfgen import canvas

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


def _story_page(c: canvas.Canvas, art: bytes, plan: dict):
    c.setFillColor(PAPER)
    c.rect(0, 0, PAGE_W, PAGE_H, stroke=0, fill=1)

    ax, ay, aw, ah = plan["art"]
    if plan["mode"] == "band" and aw < 1:  # shrunk to clear the text: never crop
        _draw_contain(c, _image(art), ax * PAGE_W, PAGE_H - (ay + ah) * PAGE_H, aw * PAGE_W, ah * PAGE_H)
    else:
        _draw_cover(c, _image(art), ax * PAGE_W, PAGE_H - (ay + ah) * PAGE_H, aw * PAGE_W, ah * PAGE_H)

    bx, by, bw, bh = plan["box"]
    x, top, w, h = bx * PAGE_W, PAGE_H - by * PAGE_H, bw * PAGE_W, bh * PAGE_H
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


def _beanstalk(c):
    stem_x = PAGE_W * 0.5
    points = [(stem_x, PAGE_H * 0.1), (stem_x - 60, PAGE_H * 0.35), (stem_x + 70, PAGE_H * 0.6), (stem_x - 10, PAGE_H * 1.02)]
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


def _forest(c):
    for x, h, color in ((0.44, 230, PINE_FAR), (0.56, 260, PINE_FAR), (0.5, 330, PINE), (0.04, 210, PINE_FAR), (0.97, 240, PINE)):
        _pine(c, PAGE_W * x, PAGE_H * 0.12, h, color)


def _cover_page(c, story: Story, name: str, portrait: bytes):
    """A designed cover: no generated art, just shapes, the title and the
    child's character reference in a frame."""
    c.linearGradient(0, PAGE_H, 0, 0, (SKY_TOP, SKY_BOTTOM), extend=True)
    c.setFillColor(SUN)
    c.circle(PAGE_W * 0.94, PAGE_H * 0.92, 44, stroke=0, fill=1)
    for color, base, rise in ((HILL_FAR, 0.2, 0.1), (HILL, 0.12, 0.08)):
        c.setFillColor(color)
        path = c.beginPath()
        path.moveTo(0, 0)
        path.lineTo(0, PAGE_H * base)
        path.curveTo(PAGE_W * 0.3, PAGE_H * (base + rise), PAGE_W * 0.6, PAGE_H * (base - rise * 0.6),
                     PAGE_W, PAGE_H * (base + rise * 0.5))
        path.lineTo(PAGE_W, 0)
        path.close()
        c.drawPath(path, stroke=0, fill=1)
    (_beanstalk if story.key == "jack" else _forest)(c)

    text_x, text_w = MARGIN * 0.8, PAGE_W * 0.36
    y = PAGE_H - MARGIN - 20
    accent = GREEN if story.key == "jack" else RED
    for text, size, color in ((story.title, 54, INK), (f"starring {name}", 32, accent)):
        lines = wrap(text, size, text_w)
        _outlined(c, lines, text_x + text_w / 2, y, color, CREAM, size)
        y -= size * LEADING * len(lines) + 14

    img = _image(portrait)
    iw, ih = img.getSize()
    box_w, box_h = PAGE_W * 0.34, PAGE_H * 0.68
    scale = min(box_w / iw, box_h / ih)
    w, h = iw * scale, ih * scale
    x, y = PAGE_W * 0.76 - w / 2, PAGE_H * 0.12
    c.setFillColor(CREAM)
    c.roundRect(x - 10, y - 10, w + 20, h + 20, 26, stroke=0, fill=1)
    _draw_contain(c, img, x, y, w, h, radius=18)


# ---------- About Me ----------


def _about_page(c, about: dict, portrait: bytes):
    c.setFillColor(PAPER)
    c.rect(0, 0, PAGE_W, PAGE_H, stroke=0, fill=1)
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


def build_pdf(story: Story, pages: list[tuple[bytes, dict]], about: dict, portrait: bytes) -> bytes:
    """pages: (art bytes, layout plan) for story pages 1-20, in order."""
    out = BytesIO()
    c = canvas.Canvas(out, pagesize=(PAGE_W, PAGE_H))
    c.setTitle(f"{story.title}, starring {about['name']}")
    _cover_page(c, story, about["name"], portrait)
    c.showPage()
    for art, plan in pages:
        _story_page(c, art, plan)
        c.showPage()
    _about_page(c, about, portrait)
    c.showPage()
    c.save()
    return out.getvalue()
