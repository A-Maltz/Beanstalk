"""
Every call this app makes to Gemini.

Ahead of time (pregen.py, once per story, stored in the database):
  make_character() - the character bible: one full-body picture of each
                     character (the hero stand-in, Mother, the wolf, ...).
  make_scene()     - each of the 20 pages, drawn with the stand-in child and
                     the cast, from their bible pictures.

Per book (main.py):
  make_hero()      - the child from the photo, as the story's hero, in the
                     story's costume. The single source of truth for the
                     child's look across the book.
  place_hero()     - one edit per page: swap the stand-in in the pre-drawn
                     scene for the child, keeping everything else.
  analyze()        - look at a finished picture: where the faces and focus
                     objects are (so text avoids them), whether the hero
                     appears exactly once and looks like the child, any
                     lettering or visible defects, and story counts (beans).
  edit_page()      - change one thing on a page the person asked to fix.

The model never draws story text; the PDF/web layer adds it. Every picture
comes back exactly the shape its template slot asks for: padding bars the
model sometimes adds are trimmed, a heavily padded picture is redrawn once,
and the rest is fitted to shape.

Calls are retried only when Gemini says it is rate limited or busy. Every
call is reported to CALL_LOG with its token counts, for cost tracking.
"""

import contextvars
import hashlib
import json
import logging
import os
import random
import re
import statistics
import time
from io import BytesIO
from typing import Callable

from google import genai
from google.genai import errors, types
from PIL import Image, ImageChops, ImageDraw, ImageEnhance, ImageFilter, ImageOps, ImageStat

import template
from stories import STYLE, Story, StoryPage

log = logging.getLogger("beanstalk.imagegen")

# Flash Lite is the cheapest image model; GEMINI_IMAGE_MODEL switches it.
MODEL = os.environ.get("GEMINI_IMAGE_MODEL", "gemini-3.1-flash-lite-image")
# Flash-Lite: about a fifth the price of 3.8 Flash for the picture checks.
DETECT_MODEL = os.environ.get("GEMINI_DETECT_MODEL", "gemini-3.1-flash-lite")

# Longest side of images sent to the model.
MAX_INPUT_SIDE = 1536
# A picture that loses more than this share of its area to padding bars is
# redrawn once rather than just cropped.
MAX_BLANK_SHARE = 0.06
# A picture within this much of the slot's shape is cropped to fit; further
# off, it would be padded with a blurred copy of itself, so it's redrawn.
FIT_TOLERANCE = 0.12
# A row-to-row jump this many times the picture's typical change means a
# flat band or a second panel was stitched on (measured on the first 40 scenes:
# good pages scored under 4, stitched ones 5 to 18).
SEAM_LIMIT = 5.0

IDENTITY = (
    "Keep the person's real facial identity so family would instantly "
    "recognize them: the same face shape and jawline, eye shape, spacing and "
    "color, eyebrow shape, nose shape and width, lip shape, ears, hairline, "
    "exact hairstyle and hair color, skin tone, and any glasses, freckles or "
    "moles. Stylize the rendering, not the features: do not swap in a "
    "generic cartoon face, and do not beautify, slim, or change their age."
)
# Dec 8: a 22-year-old came out as a boy with his stubble, jaw and brow gone,
# and looked like no one; on the pages, somewhere in between.
KEEP_AGE = (
    "Keep the person's real age: do not make them younger or older. A grown-up stays a grown-up, "
    "with their adult face, facial hair, jawline, brow and adult build; a child stays a child."
)
PROPORTIONS = (
    "Use natural, true-to-life body proportions for their age, with a "
    "normal-sized head in proportion to the body."
)
# Pages read like film stills, not posed portraits: the hero was smiling at
# the camera on most of Dec 1's Jack book.
ACTING = (
    "Acting: like a film still, every character looks at what they are doing "
    "or at whoever they are talking to, never at the camera, and their face "
    "and body show the feeling of the moment. No posed smiles at the viewer."
)
NO_TEXT = (
    "Do not draw any text, letters, words, numbers, captions, signs, logos, "
    "speech bubbles or watermarks anywhere in the image."
)


def _fill(aspect: str) -> str:
    shape = {"4:3": "wide 4:3 landscape", "3:4": "tall 3:4 portrait", "16:9": "wide 16:9 panoramic"}[aspect]
    return (f"Fill the entire {shape} frame edge to edge with one continuous scene: no "
            "borders, frames, white or gray margins, letterboxing or split panels, and no flat "
            "empty band of color or separate strip at the top or bottom (the words are placed "
            "later, over calm parts of the scene itself).")


RETRYABLE_CODES = {429, 500, 503, 504}
ATTEMPTS = 3
RETRY_WAIT_SECONDS = 4  # Doubled after each failed try.

# FAKE_IMAGES=1 (in .env, never on Render) swaps every Gemini call for a
# placeholder, so the app can be clicked through for free. Fake analysis
# fails some pictures at random so the retry loop can be watched.
FAKE_IMAGES = os.environ.get("FAKE_IMAGES") == "1"
FAKE_SECONDS = float(os.environ.get("FAKE_SECONDS", "4"))
FAKE_FAIL_RATE = float(os.environ.get("FAKE_FAIL_RATE", "0.3"))

_client: genai.Client | None = None

# Every call is reported to CALL_LOG (set by the app) with what it was for.
# CALL_CONTEXT says which book, page, purpose and attempt the current call
# belongs to; asyncio.to_thread copies context variables into the worker
# thread, so parallel pages keep their own labels.
CALL_CONTEXT: contextvars.ContextVar[dict] = contextvars.ContextVar("CALL_CONTEXT", default={})
# Set by the pipeline to the book's budget: asked before any extra picture
# this module draws on its own (the second try in _draw). None: no limit.
SPEND_GATE: contextvars.ContextVar[Callable[[float], bool] | None] = contextvars.ContextVar("SPEND_GATE", default=None)
IMAGE_COST = 0.0355  # Highest per-picture cost seen (Dec 1), rounded up.


def _may_spend(cost: float) -> bool:
    gate = SPEND_GATE.get()
    return gate is None or gate(cost)
CALL_LOG: Callable[[dict], None] | None = None

# What a fake call is logged as using, so cost pages have realistic numbers.
FAKE_USAGE = {"image": (2600, 1290), "text": (2100, 300)}


def _report(**fields) -> None:
    if CALL_LOG is None:
        return
    try:
        CALL_LOG({**CALL_CONTEXT.get(), **fields})
    except Exception:
        pass  # Cost logging must never break drawing.


def _usage(response) -> tuple[int, int, int]:
    """Input tokens, all output tokens, and how many of the output tokens
    were image (billed at the image rate; the rest at the text rate)."""
    meta = getattr(response, "usage_metadata", None)
    if meta is None:
        return 0, 0, 0
    image_tokens = sum(d.token_count or 0 for d in getattr(meta, "candidates_tokens_details", None) or []
                       if "IMAGE" in str(getattr(d, "modality", "")))
    # Thinking tokens are billed as output too, but aren't in candidates_token_count.
    thoughts = getattr(meta, "thoughts_token_count", 0) or 0
    return (meta.prompt_token_count or 0), (meta.candidates_token_count or 0) + thoughts, image_tokens


def _get_client() -> genai.Client:
    global _client
    if _client is None:
        api_key = os.environ.get("GEMINI_API_KEY")
        if not api_key:
            raise RuntimeError("GEMINI_API_KEY is not set")
        _client = genai.Client(api_key=api_key)
    return _client


def load_image(data: bytes) -> Image.Image:
    """Open an image upright (phone photos store rotation in EXIF) and no
    bigger than the model needs."""
    image = ImageOps.exif_transpose(Image.open(BytesIO(data))).convert("RGB")
    image.thumbnail((MAX_INPUT_SIDE, MAX_INPUT_SIDE))
    return image


def _generate(model: str, contents: list, config: types.GenerateContentConfig):
    """One generate_content call, retried on rate limits and server errors.
    Every try is reported, failed ones too (they can still be billed)."""
    wait = RETRY_WAIT_SECONDS
    for attempt in range(1, ATTEMPTS + 1):
        started = time.perf_counter()
        try:
            response = _get_client().models.generate_content(model=model, contents=contents, config=config)
            tokens_in, tokens_out, image_tokens = _usage(response)
            images = sum(
                1
                for c in response.candidates or []
                for p in (c.content.parts if c.content else None) or []
                if p.inline_data is not None
            )
            _report(model=model, input_tokens=tokens_in, output_tokens=tokens_out, image_tokens=image_tokens, images=images,
                    ms=int((time.perf_counter() - started) * 1000), ok=True, transport_retry=attempt - 1)
            return response
        except errors.APIError as exc:
            _report(model=model, ms=int((time.perf_counter() - started) * 1000), ok=False,
                    error=f"{exc.code}: {exc}"[:300], transport_retry=attempt - 1)
            if exc.code not in RETRYABLE_CODES:
                raise
            if attempt == ATTEMPTS:
                raise RuntimeError(
                    "Gemini is busy right now (rate limit or server overload, "
                    f"code {exc.code}). Wait a minute, then press Redraw."
                ) from exc
            time.sleep(wait)
            wait *= 2


# ---------- Drawing ----------


def _as_part(image: Image.Image) -> types.Part:
    """A reference image as JPEG. The SDK would send a PIL image as PNG,
    several times the bytes: with 20 pages in flight on Render's 512 MB
    instance that ran it out of memory (Dec 8, two books killed mid-build)."""
    out = BytesIO()
    image.save(out, "JPEG", quality=92)
    return types.Part.from_bytes(data=out.getvalue(), mime_type="image/jpeg")


def _call_model(prompt: str, *images: Image.Image, aspect: str) -> bytes:
    """One prompt + reference images in, one image's bytes out."""
    if FAKE_IMAGES:
        seconds = FAKE_SECONDS * random.uniform(1, 1.5)
        time.sleep(seconds)
        _report(model=MODEL, input_tokens=FAKE_USAGE["image"][0], output_tokens=FAKE_USAGE["image"][1],
                images=1, ms=int(seconds * 1000), ok=True, fake=True)
        return _placeholder(prompt, aspect, images[0] if images else None)
    response = _generate(
        MODEL,
        [prompt, *(_as_part(i) for i in images)],
        types.GenerateContentConfig(
            response_modalities=["IMAGE"],
            image_config=types.ImageConfig(aspect_ratio=aspect),
        ),
    )
    candidate = response.candidates[0] if response.candidates else None
    parts = candidate.content.parts if candidate and candidate.content else None
    for part in parts or []:
        if part.inline_data is not None:
            return part.inline_data.data
    raise RuntimeError(
        "Gemini returned no image (likely blocked by a safety filter). "
        f"Text response: {response.text!r}"
    )


def _placeholder(prompt: str, aspect: str, base: Image.Image | None) -> bytes:
    """Test-mode picture: a colored scene (hue from the prompt), with a marker
    where the hero would be when an edit is asked for."""
    w, h = (int(n) for n in aspect.split(":"))
    size = (1152, round(1152 * h / w)) if w >= h else (round(1152 * w / h), 1152)
    hue = int(hashlib.md5(prompt[:300].encode()).hexdigest()[:2], 16)
    if base is not None and "Replace the" in prompt:
        image = base.resize(size)
        draw = ImageDraw.Draw(image)
        cx, cy, r = size[0] * 0.3, size[1] * 0.6, size[1] * 0.12
        draw.ellipse((cx - r, cy - r, cx + r, cy + r), fill=(240, 190, 150), outline=(80, 50, 30), width=6)
    else:
        image = Image.new("RGB", size)
        top = Image.new("RGB", size, ImageColor_hsv(hue / 255, 0.35, 0.95))
        bottom = Image.new("RGB", size, ImageColor_hsv((hue / 255 + 0.3) % 1, 0.45, 0.65))
        image.paste(top)
        image.paste(bottom, mask=Image.linear_gradient("L").resize(size))
    out = BytesIO()
    image.save(out, "PNG")
    return out.getvalue()


def ImageColor_hsv(h, s, v):
    import colorsys
    return tuple(int(c * 255) for c in colorsys.hsv_to_rgb(h, s, v))


def _is_blank_strip(strip: Image.Image) -> bool:
    """A padding bar: flat and a light, colorless gray or white."""
    stat = ImageStat.Stat(strip)
    r, g, b = stat.mean
    return max(stat.stddev) < 6 and min(r, g, b) > 170 and max(r, g, b) - min(r, g, b) < 14


def _trim_bars(image: Image.Image) -> Image.Image:
    w, h = image.size
    top, bottom, left, right = 0, h, 0, w
    while top < h // 2 and _is_blank_strip(image.crop((0, top, w, top + 1))):
        top += 1
    while bottom > h // 2 and _is_blank_strip(image.crop((0, bottom - 1, w, bottom))):
        bottom -= 1
    while left < w // 2 and _is_blank_strip(image.crop((left, top, left + 1, bottom))):
        left += 1
    while right > w // 2 and _is_blank_strip(image.crop((right - 1, top, right, bottom))):
        right -= 1
    return image.crop((left, top, right, bottom))


def _fit(image: Image.Image, aspect: str, flat: bool = False) -> Image.Image:
    """Make the picture exactly the slot's shape: crop a little overflow, or
    center it whole over a blurred copy of itself if it's far off."""
    aw, ah = (int(n) for n in aspect.split(":"))
    target = aw / ah
    w, h = image.size
    if abs((w / h) / target - 1) < FIT_TOLERANCE:
        if w / h > target:
            new_w = round(h * target)
            return image.crop(((w - new_w) // 2, 0, (w - new_w) // 2 + new_w, h))
        new_h = round(w / target)
        return image.crop((0, (h - new_h) // 2, w, (h - new_h) // 2 + new_h))
    out_w = max(w, round(h * target))
    size = (out_w, round(out_w / target))
    if flat:
        # A character sheet on plain gray: pad with that gray. A blurred
        # copy left smeared strips down the sides of the cover portrait.
        edge = ImageStat.Stat(image.crop((0, 0, max(2, w // 30), h))).median
        backdrop = Image.new("RGB", size, tuple(int(c) for c in edge))
    else:
        backdrop = ImageOps.fit(image, size).filter(ImageFilter.GaussianBlur(40))
        backdrop = ImageEnhance.Brightness(backdrop).enhance(0.85)
    image = ImageOps.contain(image, size)
    backdrop.paste(image, ((size[0] - image.width) // 2, (size[1] - image.height) // 2))
    return backdrop


def _off_shape(image: Image.Image, aspect: str) -> float:
    aw, ah = (int(n) for n in aspect.split(":"))
    return abs((image.width / image.height) / (aw / ah) - 1)


def _draw(prompt: str, *images: Image.Image, aspect: str, flat: bool = False) -> bytes:
    """Generate one picture and return it as a PNG of exactly `aspect`. A
    picture with padding bars, or the wrong shape (which _fit would have to
    pad with a blurred copy), is drawn once more and the better one kept."""
    best, best_bad = None, None
    for _ in range(2):
        raw = Image.open(BytesIO(_call_model(prompt, *images, aspect=aspect))).convert("RGB")
        trimmed = _trim_bars(raw)
        blank = 1 - (trimmed.width * trimmed.height) / (raw.width * raw.height)
        bad = max(blank - MAX_BLANK_SHARE, 0) + max(_off_shape(trimmed, aspect) - FIT_TOLERANCE, 0)
        if best_bad is None or bad < best_bad:
            best, best_bad = trimmed, bad
        if bad == 0:
            break
        if not _may_spend(IMAGE_COST):
            log.warning("picture has bars or the wrong shape, but the book's budget is spent; keeping it")
            break
    out = BytesIO()
    _fit(best, aspect, flat).save(out, "PNG")
    return out.getvalue()


def _cast_lines(story: Story, keys) -> str:
    return "\n".join(f"- {story.character(k).name}: {story.character(k).description}" for k in keys)


def make_character(story: Story, key: str, hero_bytes: bytes | None = None) -> bytes:
    """A bible picture: one character, full body, on plain gray."""
    character = story.character(key)
    prompt = (
        f"Character design sheet for a {story.title} picture book: "
        f"{character.description}.\n"
        f"Art style: {STYLE}\n"
        + (f"Pose: {character.pose} One character only.\n" if character.pose else
           "Pose: full body from head to feet, standing, three-quarter view, "
           "friendly, evenly lit, on a plain light-gray background. One character "
           f"only. {PROPORTIONS}\n")
        + NO_TEXT
    )
    images = [load_image(hero_bytes)] if hero_bytes else []
    if images:
        prompt += "\nMatch the art style of the attached picture exactly."
    return _draw(prompt, *images, aspect="3:4")


def make_scene(story: Story, page: StoryPage, refs: dict[str, bytes]) -> bytes:
    """A page drawn ahead of time, with the hero stand-in and the cast,
    each matched to their bible picture."""
    slot = template.slot(page.number)
    keys = (["hero"] if page.hero else []) + list(page.cast)
    images = [load_image(refs[k]) for k in keys if k in refs]
    named = [k for k in keys if k in refs]
    ref_lines = "\n".join(
        f"Image {i + 1} shows {story.character(k).name}." for i, k in enumerate(named)
    )
    hero_line = (
        f"The hero (the child in image 1, wearing {story.costume}): {page.hero}. "
        "The hero appears exactly once."
        if page.hero else "The hero is not in this picture."
    )
    prompt = (
        f"A still frame for page {page.number} of a 3D animated {story.title} picture book.\n"
        f"Art style: {STYLE}\n"
        f"Scene: {page.scene}\n"
        f"{hero_line}\n"
        + (f"Other characters (draw each exactly as in their image, once):\n{_cast_lines(story, page.cast)}\n" if page.cast else "")
        + (f"{ref_lines}\n" if ref_lines else "")
        + f"{ACTING}\n"
        f"Light and palette: {page.light}\n"
        f"Composition: {slot.quiet_prompt} Make sure these are clearly visible: {', '.join(page.focus)}.\n"
        f"{_fill(slot.aspect)}\n{PROPORTIONS}\n{NO_TEXT}"
    )
    return _draw(prompt, *images, aspect=slot.aspect)


def make_hero(photo_bytes: bytes, story: Story, may_redraw=lambda: True) -> bytes:
    """The child from the photo as this story's hero: full body, in the
    costume, on plain gray. Every page copies this."""
    prompt = (
        f"Create a character reference image of the person in this photo as the "
        f"hero of a {story.title} picture book.\n"
        f"{KEEP_AGE}\n"
        f"Art style: {STYLE}\n"
        f"Identity: {IDENTITY}\n"
        f"Clothes: {story.costume}.\n"
        "Pose: full body from head to feet, standing, facing the viewer, arms "
        "relaxed, a friendly natural smile, evenly front-lit, on a plain "
        f"light-gray background. {PROPORTIONS} Render the face crisply, in "
        f"high detail.\n{NO_TEXT}"
    )
    best = None
    for _ in range(2):
        data = _draw(prompt, load_image(photo_bytes), aspect="3:4", flat=True)
        busy = edge_busyness(data)
        if best is None or busy < best[1]:
            best = (data, busy)
        if busy <= EDGE_LIMIT:
            break
        if not may_redraw():  # Over the book's budget: keep this one.
            log.warning("hero has a busy edge (%.0f) but the budget is spent; keeping it", busy)
            break
        log.warning("hero has a busy edge (%.0f), probably a stitched-on strip; drawing it again", busy)
    return best[0]


# The hero is drawn on plain gray, so its side edges are nearly flat: 8-16 on
# every good one so far. One came back with a strip of forest pasted down
# its left side (53), and the hero is the cover and About Me portrait.
EDGE_LIMIT = 35.0


def edge_busyness(image_bytes: bytes) -> float:
    gray = Image.open(BytesIO(image_bytes)).convert("L")
    w, h = gray.size
    strip = max(2, int(w * 0.06))
    return max(ImageStat.Stat(gray.crop(box)).stddev[0] for box in ((0, 0, strip, h), (w - strip, 0, w, h)))


LOOK_PROMPT = (
    'Describe the child in this picture for an illustrator, in JSON: "hair_color", "hair_style" '
    '(length, texture, parting), "skin_tone", "eye_color", "apparent_age" (years), "face" (shape and any '
    "distinctive features such as freckles, glasses, eyebrows). Short phrases. Also "
    '"face_box": the box around the child\'s face, hair included, as [ymin, xmin, ymax, xmax] on a 0-1000 scale.'
)
LOOK_FIELDS = ("hair_color", "hair_style", "skin_tone", "eye_color", "apparent_age", "face")


def describe_child(image_bytes: bytes) -> dict:
    """The hero's looks in words, once per book. Edits follow a spelled-out
    difference ("black hair", not the stand-in's brown) far better than "use
    image 2": tested Nov 16, the plain prompt left the stand-in's hair and face."""
    if FAKE_IMAGES:
        return {"hair_color": "dark brown", "hair_style": "short and wavy", "skin_tone": "light",
                "eye_color": "brown", "apparent_age": "6", "face": "round face",
                "face_box": [40, 380, 200, 620]}
    response = _generate(DETECT_MODEL, [LOOK_PROMPT, _as_part(load_image(image_bytes))],
                         types.GenerateContentConfig(response_mime_type="application/json", temperature=0))
    raw = json.loads(response.text or "{}")
    if isinstance(raw, list):
        raw = next((item for item in raw if isinstance(item, dict)), {})
    looks = {k: str(raw.get(k, "")).strip() for k in LOOK_FIELDS if raw.get(k)}
    box = raw.get("face_box")
    if isinstance(box, dict):
        box = box.get("box_2d")
    if isinstance(box, list) and len(box) == 4:
        looks["face_box"] = box
    return looks


def looks_text(looks: dict) -> str:
    age = re.sub(r"\s*(years?|yrs?)( old)?\s*$", "", looks.get("apparent_age", ""))
    parts = [
        f"{looks['hair_color']} hair" if looks.get("hair_color") else "",
        looks.get("hair_style", ""),
        f"{looks['skin_tone']} skin" if looks.get("skin_tone") else "",
        f"{looks['eye_color']} eyes" if looks.get("eye_color") else "",
        f"about {age} years old" if age else "",
        looks.get("face", ""),
    ]
    return "; ".join(p for p in parts if p)


OTHERS_KEEP_FACES = (
    "Only the hero changes. Every other person (mother, giant, old man, grandmother, anyone) keeps "
    "exactly their own face, hair, age and look from image 1; none of them may take on the new "
    "child's features."
)


def hero_face(hero: bytes, looks: dict | None) -> Image.Image | None:
    """The hero sheet's face, cropped and enlarged. On the full-body sheet
    the face is ~100 px, too little to copy a likeness from (Dec 8: pages
    looked like a generic child). The box comes from describe_child; older
    books have none."""
    box = (looks or {}).get("face_box")
    try:
        y0, x0, y1, x1 = (min(max(float(v) / 1000, 0.0), 1.0) for v in box)
    except (TypeError, ValueError):
        return None
    if y1 - y0 < 0.03 or x1 - x0 < 0.03:
        return None
    image = load_image(hero)
    w, h = image.size
    pad_y, pad_x = (y1 - y0) * 0.35, (x1 - x0) * 0.35  # Room for hair, ears and chin.
    crop = image.crop((int(max(x0 - pad_x, 0) * w), int(max(y0 - pad_y, 0) * h),
                       int(min(x1 + pad_x, 1) * w), int(min(y1 + pad_y, 1) * h)))
    scale = 768 / max(crop.size)
    return crop.resize((round(crop.width * scale), round(crop.height * scale)), Image.LANCZOS)


def place_hero(scene: bytes, hero: bytes, photo: bytes, story: Story, page: StoryPage,
               problems: list[str] | None = None, looks: dict | None = None) -> bytes:
    """Swap the stand-in child in a pre-drawn scene for this book's child.
    Both the stand-in's looks and the new child's are spelled out, so the
    edit knows exactly what has to change.

    The real photo is not sent (Dec 2): with it, faces turned photoreal and
    copied the photo's smile at the camera. The hero sheet is the likeness;
    the scene's stand-in is the acting (head turn, gaze, expression)."""
    slot = template.slot(page.number)
    fix = ""
    if problems:
        fix = "The last attempt had these problems; avoid them: " + "; ".join(problems) + "\n"
    must = f"The new child must have: {looks_text(looks)}. " if looks else ""
    face = hero_face(hero, looks)
    prompt = (
        "Image 1 is a finished frame from a 3D animated picture book. The child in it, wearing "
        f"{story.costume}, is only a placeholder ({story.character('hero').description}). Replace that "
        "child with the person in image 2, the character sheet.\n"
        f"{KEEP_AGE} Draw the hero at the age, height and build shown on the sheet, even though the "
        "placeholder is a child.\n"
        "From image 2 take only who the child is: face shape, eyes, nose, hair color and hairstyle, "
        "skin tone. Draw them exactly as on the sheet, the same on every page. "
        + ("Image 3 is a close-up of the same child's face: match its features closely so the child "
           "is easy to recognize. " if face is not None else "")
        + "Do NOT copy image 2's "
        "pose, head angle, gaze or smile: image 2 is a reference portrait, not part of the scene.\n"
        f"{must}The placeholder's face, hair and features must not remain.\n"
        "From image 1 keep the acting exactly: the body pose, the turn of the head, where the eyes "
        f"look, and the facial expression ({page.hero}); keep the position, size in the frame and "
        "the costume. The child looks at what they are doing or at the other characters, not at "
        "the camera.\n"
        "Draw the face in the same stylized 3D animated way as the other characters in image 1 "
        "(large expressive eyes, soft rounded features), not realistic.\n"
        f"{OTHERS_KEEP_FACES}\n"
        "Change nothing else: every other character, the background, "
        "composition, camera, lighting and colors stay exactly as they are. "
        "The hero appears exactly once.\n"
        f"Art style: {STYLE}\n{fix}"
        f"{_fill(slot.aspect)}\n{NO_TEXT}"
    )
    images = [load_image(scene), load_image(hero)] + ([face] if face is not None else [])
    return _draw(prompt, *images, aspect=slot.aspect)


def edit_page(page_bytes: bytes, hero: bytes, photo: bytes, aspect: str, instruction: str) -> bytes:
    """Change one thing on a finished page, keeping everything else."""
    prompt = (
        f"Edit the first image. Change only this: {instruction.rstrip('.')}.\n"
        "Keep everything else exactly as it is - composition, camera, "
        f"lighting, palette and background. Art style: {STYLE} The hero must "
        "still match the character sheet (second image) in face, hair and clothes, drawn in the "
        f"same stylized 3D way as the rest of the picture.\n{OTHERS_KEEP_FACES}\n"
        f"{_fill(aspect)}\n{NO_TEXT}"
    )
    # The photo isn't sent: with it, faces turn photoreal (see place_hero).
    return _draw(prompt, load_image(page_bytes), load_image(hero), aspect=aspect)


# ---------- Checking ----------


def _boxes(items) -> list[tuple[float, float, float, float]]:
    out = []
    for item in items or []:
        try:
            y0, x0, y1, x1 = (min(max(float(v) / 1000, 0.0), 1.0) for v in item["box_2d"])
        except (KeyError, TypeError, ValueError):
            continue
        if y1 > y0 and x1 > x0:
            out.append((y0, x0, y1, x1))
    return out


def analyze(image_bytes: bytes, story: Story, page: StoryPage, hero_ref: bytes | None) -> dict:
    """Look at one finished picture. Returns boxes (top, left, bottom, right
    as fractions of the picture) for faces, focus objects, the hero and any
    lettering; how much the hero looks like the reference (1-5); story
    counts; visible defects; and a verdict: problems (empty = pass) and a
    score for picking the best of several attempts."""
    if FAKE_IMAGES:
        _report(model=DETECT_MODEL, input_tokens=FAKE_USAGE["text"][0], output_tokens=FAKE_USAGE["text"][1],
                ms=0, ok=True, fake=True)
        time.sleep(0.3)
        fail = random.random() < FAKE_FAIL_RATE
        found = {
            "seam": 0.0,
            "faces": [(0.48, 0.24, 0.72, 0.36)] if page.hero else [],
            "focus": [], "hero": [(0.45, 0.2, 0.9, 0.4)] if page.hero else [],
            "lettering": [], "likeness": 3 if fail else 5, "mismatch": ["hair_color"] if fail else [],
            "count": page.count[1] if page.count else None, "defects": [],
        }
        return _verdict(found, page, hero_ref is not None)

    focus_list = "\n".join(f"  - {f}" for f in page.focus) or "  (none)"
    count_line = (f'- "count": how many {page.count[0]} are visible (count each one separately).\n'
                  if page.count else "")
    hero_line = (
        f'- "hero": a box around every child wearing {story.costume}.\n'
        '- "match": compare that child with the child in the second image, judged strictly, each "same" or '
        '"different": {"hair_color", "hair_style", "skin_tone", "apparent_age", "face_shape"}. '
        "Ignore the change of art style. null if there is no such child.\n"
        if page.hero else
        '- "hero": a box around any child in the picture ([] if none).\n- "likeness": 0.\n'
    )
    prompt = (
        "You are checking an illustration for a children's picture book. Return JSON:\n"
        '- "faces": every face or head of a person or animal, including small ones and heads seen from behind.\n'
        f'- "focus": for each of these, a box around it if it is visible:\n{focus_list}\n'
        f"{hero_line}"
        '- "lettering": any written letters, words, numbers or signs drawn in the picture.\n'
        f"{count_line}"
        '- "defects": short descriptions of clearly visible mistakes only: extra or missing limbs or '
        "fingers, a malformed or melted face, the same character drawn twice, a character cut in half. "
        "[] if none.\n"
        'Each box is {"box_2d": [ymin, xmin, ymax, xmax]} on a 0-1000 scale. Use [] when there are none.'
    )
    contents = [prompt, _as_part(load_image(image_bytes))]
    if hero_ref and page.hero:
        contents.append(_as_part(load_image(hero_ref)))
    response = _generate(DETECT_MODEL, contents,
                         types.GenerateContentConfig(response_mime_type="application/json"))
    raw = json.loads(response.text or "{}")
    # Flash-Lite sometimes wraps the object in a list.
    if isinstance(raw, list):
        raw = next((item for item in raw if isinstance(item, dict)), {})
    if not isinstance(raw, dict):
        raise RuntimeError(f"The picture check returned something unreadable: {response.text[:200]!r}")
    found = {
        "faces": _boxes(raw.get("faces")),
        "focus": _boxes(raw.get("focus")),
        "hero": _boxes(raw.get("hero")),
        "lettering": _boxes(raw.get("lettering")),
        "count": raw.get("count"),
        "defects": [str(d) for d in raw.get("defects") or []][:5],
        "seam": round(seam_score(image_bytes), 1),
    }
    # Likeness from a feature-by-feature comparison: one 1-5 "how alike" score
    # let a page through with the stand-in's hair and face still on it.
    match = raw.get("match") if isinstance(raw.get("match"), dict) else {}
    found["mismatch"] = [k for k in MATCH_FEATURES if str(match.get(k, "")).lower().startswith("diff")]
    found["likeness"] = max(1, 5 - len(found["mismatch"])) if match else 0
    return _verdict(found, page, hero_ref is not None)


def _rows_mean(gray: Image.Image) -> list[float]:
    w, h = gray.size
    return [ImageStat.Stat(gray.crop((0, y, w, y + 1))).mean[0] for y in range(h)]


def seam_score(image_bytes: bytes) -> float:
    """How sharply the picture changes from one row to the next, at its
    worst, compared with its typical row-to-row change. A flat band of empty
    color or a second strip stitched on scores high."""
    gray = Image.open(BytesIO(image_bytes)).convert("L")
    gray = gray.resize((240, max(2, round(240 * gray.height / gray.width))))
    w, h = gray.size
    change = _rows_mean(ImageChops.difference(gray.crop((0, 0, w, h - 1)), gray.crop((0, 1, w, h))))
    middle = change[int(h * 0.1):int(h * 0.9)] or change
    return max(middle) / max(statistics.median(change), 0.5)


MATCH_FEATURES = ("hair_color", "hair_style", "skin_tone", "apparent_age", "face_shape")
# Any of these differing fails the page. Hair style, age and face shape only
# lower the score (best-of-three still prefers the closest): on a real book
# (Nov 16) the checker called them "different" on 14 of 20 good pages, just
# from the cartoon style and the small figure, and the retries pushed the
# book to 94s and $1.41.
MUST_MATCH = ("hair_color", "skin_tone")


def _verdict(found: dict, page: StoryPage, check_likeness: bool) -> dict:
    problems = []
    if found.get("seam", 0) > SEAM_LIMIT:
        problems.append("there is a flat empty band or a separate strip across the picture; "
                        "paint one continuous scene that fills the whole frame")
    if page.hero:
        n = len(found["hero"])
        if n > 1 or (n == 0 and not page.face_hidden):
            problems.append("the hero is missing" if n == 0 else f"the hero appears {n} times")
        wrong = [k.replace("_", " ") for k in found.get("mismatch", []) if k in MUST_MATCH]
        if check_likeness and n and wrong and not page.face_hidden:
            problems.append(f"the hero's {', '.join(wrong)} don't match the child in the reference")
    if found["lettering"]:
        problems.append("there is lettering drawn in the picture")
    if page.count and found["count"] is not None and int(found["count"]) != page.count[1]:
        problems.append(f"it shows {found['count']} {page.count[0]}, the story says {page.count[1]}")
    problems += found["defects"]
    found["problems"] = problems
    found["score"] = (found["likeness"] if page.hero and not page.face_hidden else 5) * 2 - 4 * len(problems)
    return found
