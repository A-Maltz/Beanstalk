"""
Where the story text goes on a page. The text must never cover a face or
anything the page needs the reader to see, and that is decided here, by
measuring the finished picture, not left to the image model.

place() returns a plan both the PDF (book.py) and the web reader draw from,
so the two always match:

    {"mode": "overlay" | "column" | "band",
     "art":  [x, y, w, h]      where the picture goes, page fractions
     "box":  [x, y, w, h]      the text block, page fractions
     "lines": [...], "size": points, "align": "center" | "left",
     "color": "ink" | "cream", "backing": bool}

Full pages (template layout "full"): every candidate block - each allowed
zone, at three widths (wide and centered, left half, right half) and three
font sizes, at every height in steps - is tested against the protected
boxes (faces and focus objects found on the picture, padded). Any overlap
rules a candidate out; there is no "small overlap is fine". Of the clear
ones, the best scores well on: the slot's preferred zone, a calm patch of
picture behind it (easier to read), a large font, and hugging the page edge
of its zone. If nothing is clear, the picture is shrunk (never cropped) to
leave a plain band for the text: the text can't cover the story because it
is no longer on the art at all.

Split and framed pages give the text its own paper area by design.
"""

from pathlib import Path

from PIL import Image, ImageFilter, ImageStat
from reportlab.lib.utils import simpleSplit
from reportlab.pdfbase import pdfmetrics
from reportlab.pdfbase.ttfonts import TTFont

import template

FONT = "Fredoka"
pdfmetrics.registerFont(TTFont(FONT, str(Path(__file__).parent / "static/fonts/Fredoka-SemiBold.ttf")))

PAGE_W, PAGE_H = template.PAGE_W_IN * 72, template.PAGE_H_IN * 72
MARGIN = 0.45 * 72
LEADING = 1.22
SIZES = (30, 26, 22)
STEP = 10  # points between candidate heights
FACE_PAD = 0.025  # protected boxes grow by this much (page fraction) each way
BAND = 0.24  # height of the fallback text band, page fraction


def wrap(text: str, size: float, max_width: float) -> list[str]:
    """Wrap, then narrow the box as far as possible without adding a line,
    so lines come out even instead of leaving one orphan word."""
    lines = simpleSplit(text, FONT, size, max_width)
    width = max_width
    while width > max_width * 0.45:
        narrower = simpleSplit(text, FONT, size, width - 8)
        if len(narrower) > len(lines):
            break
        width -= 8
    return simpleSplit(text, FONT, size, width)


def _block(text: str, size: float, max_width: float) -> tuple[list[str], float, float]:
    lines = wrap(text, size, max_width)
    width = max(pdfmetrics.stringWidth(line, FONT, size) for line in lines)
    return lines, width, len(lines) * size * LEADING


def _overlaps(box, protected) -> bool:
    x, y, w, h = box
    for top, left, bottom, right in protected:
        if (x < right + FACE_PAD and x + w > left - FACE_PAD
                and y < bottom + FACE_PAD and y + h > top - FACE_PAD):
            return True
    return False


class _Picture:
    """Brightness and busyness of regions of the art, for scoring."""

    def __init__(self, image: Image.Image):
        small = image.convert("L").resize((160, 120))
        self.gray = small
        self.edges = small.filter(ImageFilter.FIND_EDGES)

    def _crop(self, im, box):
        x, y, w, h = box
        W, H = im.size
        return im.crop((int(x * W), int(y * H), max(int(x * W) + 1, int((x + w) * W)), max(int(y * H) + 1, int((y + h) * H))))

    def busy(self, box) -> float:
        return ImageStat.Stat(self._crop(self.edges, box)).mean[0] / 255

    def bright(self, box) -> float:
        return ImageStat.Stat(self._crop(self.gray, box)).mean[0] / 255


def _art_fit(art_box) -> list[float]:
    return list(art_box)


def place(slot: template.Slot, text: str, image: Image.Image, protected: list) -> dict:
    """protected: (top, left, bottom, right) boxes as fractions of the art."""
    if slot.layout == "full":
        plan = _full(slot, text, image, protected)
        if plan:
            return plan
        return _band(slot, text, image, protected)
    if slot.layout.startswith("split"):
        return _column(slot, text)
    return _framed(slot, text)


def _full(slot, text, image, protected):
    picture = _Picture(image)
    best, best_score = None, None
    widths = (
        ("center", PAGE_W - 2 * MARGIN, None),
        ("left", PAGE_W * 0.5 - MARGIN, MARGIN),
        ("right", PAGE_W * 0.5 - MARGIN, PAGE_W * 0.5),
    )
    for size_rank, size in enumerate(SIZES):
        for shape, max_w, x0 in widths:
            lines, w, h = _block(text, size, max_w)
            pad = size * 0.35
            bw, bh = w + 2 * pad, h + 2 * pad
            x = (PAGE_W - bw) / 2 if x0 is None else (x0 + (max_w - w) / 2 - pad)
            y = MARGIN - pad
            while y + bh <= PAGE_H - MARGIN + pad:
                center = (y + bh / 2) / PAGE_H
                for zone_rank, zone in enumerate(slot.zones):
                    lo, hi = template.ZONES[zone]
                    if not lo <= center <= hi:
                        continue
                    box = (x / PAGE_W, y / PAGE_H, bw / PAGE_W, bh / PAGE_H)
                    if _overlaps(box, protected):
                        continue
                    busy = picture.busy(box)
                    # Hug the page edge of the zone (top zone: near the top).
                    anchor = {"top": MARGIN, "bottom": PAGE_H - MARGIN - bh, "middle": (PAGE_H - bh) / 2}[zone]
                    score = (
                        zone_rank * 3.0
                        + size_rank * 1.2
                        + (0 if shape == "center" else 0.8)
                        + busy * 8
                        + abs(y - anchor) / PAGE_H * 3
                    )
                    if best_score is None or score < best_score:
                        best_score = score
                        best = {"box": box, "lines": lines, "size": size, "busy": busy,
                                "align": "center"}
                    break
                y += STEP
    if best is None:
        return None
    bright = picture.bright(best["box"])
    return {
        "mode": "overlay",
        "art": [0.0, 0.0, 1.0, 1.0],
        "box": [round(v, 4) for v in best["box"]],
        "lines": best["lines"],
        "size": best["size"],
        "align": "center",
        "color": "ink" if bright > 0.5 else "cream",
        # A soft paper panel behind text on a busy patch keeps it readable.
        "backing": best["busy"] > 0.12,
    }


def _band(slot, text, image, protected):
    """Nothing clear on the art: shrink the picture and give the text a
    band of its own, on whichever side covers less of the story."""
    top_weight = sum(1 for t, _, b, _ in protected if (t + b) / 2 < 0.5)
    band_top = top_weight <= len(protected) - top_weight
    art_h = 1 - BAND
    art_w = art_h  # same proportion as the page: keeps the 4:3 art uncropped
    art = [(1 - art_w) / 2, BAND if band_top else 0.0, art_w, art_h]
    band_y = 0.0 if band_top else art_h
    lines, size, w, h = _fit(text, PAGE_W - 2 * MARGIN, BAND * PAGE_H - 0.3 * 72)
    return {
        "mode": "band",
        "art": art,
        "box": [(PAGE_W - w) / 2 / PAGE_W, band_y + (BAND - h / PAGE_H) / 2, w / PAGE_W, h / PAGE_H],
        "lines": lines, "size": size, "align": "center", "color": "ink", "backing": False,
    }


def _fit(text, max_w, max_h):
    for size in SIZES + (19, 16):
        lines, w, h = _block(text, size, max_w)
        if h <= max_h:
            return lines, size, w, h
    return lines, size, w, h


def _column(slot, text):
    ax, ay, aw, ah = slot.art_box
    col_x = (aw if ax == 0 else 0.0)
    col_w = 1 - aw
    max_w = col_w * PAGE_W - 2 * MARGIN
    lines, size, w, h = _fit(text, max_w, PAGE_H - 2 * MARGIN)
    return {
        "mode": "column",
        "art": [ax, ay, aw, ah],
        "box": [col_x + (col_w - w / PAGE_W) / 2, (1 - h / PAGE_H) / 2, w / PAGE_W, h / PAGE_H],
        "lines": lines, "size": size, "align": "center", "color": "ink", "backing": False,
    }


def _framed(slot, text):
    ax, ay, aw, ah = slot.art_box
    band = 1 - ah
    lines, size, w, h = _fit(text, PAGE_W - 2 * MARGIN, band * PAGE_H - 0.35 * 72)
    return {
        "mode": "band",
        "art": [ax, ay, aw, ah],
        "box": [(1 - w / PAGE_W) / 2, ah + (band - h / PAGE_H) / 2, w / PAGE_W, h / PAGE_H],
        "lines": lines, "size": size, "align": "center", "color": "ink", "backing": False,
    }


def protected_boxes(slot: template.Slot, found: dict) -> list:
    """Analysis boxes are fractions of the art image; on a full page that's
    the page. Faces, focus objects and the hero all count."""
    return list(found.get("faces", [])) + list(found.get("focus", [])) + list(found.get("hero", []))
