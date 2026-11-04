"""
Wraps the calls this app makes to Gemini:

1. make_reference() - turn the uploaded photo into one full-body character
   reference of the child as Jack. This image is the single source of truth
   for the child's clothes and look for the whole book.
2. render_page()    - draw one storyboard page, passing that same reference
   image, the original photo (so the face stays the child's, not a generic
   cartoon's) and the book's style string, unchanged, every time.
3. edit_page()      - change one thing on an already-drawn page instead of
   regenerating it, so everything else on the page stays put.
4. inspect_page()   - ask a fast text model where the faces are on a finished
   page, so the story text can be placed where it won't cover one, and how
   many beans it shows.

The model never draws the story text: every prompt asks for no lettering,
and the PDF layer adds the text afterwards.

Every page image comes back exactly 4:3. The model sometimes copies the tall
reference's shape and pads the picture with white or gray bars; those are
trimmed off, a heavily padded page is redrawn once, and whatever is left is
fitted to 4:3.

Calls are retried only when Gemini says it is rate limited or temporarily
unavailable. Safety blocks are never retried: the same prompt would just be
blocked again.
"""

import json
import os
import random
import time
from io import BytesIO

from google import genai
from google.genai import errors, types
from PIL import Image, ImageEnhance, ImageFilter, ImageOps, ImageStat

from story import CAST, Page

# The image model. gemini-2.5-flash-image is being retired. Flash Lite is the
# cheapest (~$0.034/image); set GEMINI_IMAGE_MODEL=gemini-3.1-flash-image for
# the full model (~$0.067/image) to compare quality.
MODEL = os.environ.get("GEMINI_IMAGE_MODEL", "gemini-3.1-flash-lite-image")
# gemini-2.5-flash is closed to new API keys; this is its named successor.
DETECT_MODEL = "gemini-3.8-flash"
ASPECT_RATIO = "4:3"
PAGE_ASPECT = 4 / 3

# Longest side of images sent to the model. Phone photos are far bigger than
# the model needs, and bigger uploads only make the call slower.
MAX_INPUT_SIDE = 1536

# A page that loses more than this share of its area to padding bars is
# redrawn once rather than just cropped.
MAX_BLANK_SHARE = 0.06

IDENTITY = (
    "Keep the child's real facial identity so family would instantly "
    "recognize them: the same face shape and jawline, eye shape, spacing and "
    "color, eyebrow shape, nose shape and width, lip shape, ears, hairline, "
    "exact hairstyle and hair color, skin tone, and any glasses, freckles or "
    "moles. Stylize the rendering, not the features: do not swap in a "
    "generic cartoon face, and do not beautify, slim, or change their age."
)

# Spelled out because the style's "large expressive eyes" and any talk of
# showing the face clearly can tip the model into a big-head caricature.
PROPORTIONS = (
    "Use natural, true-to-life body proportions for their age, with a "
    "normal-sized head in proportion to the body."
)

# The reference image is tall; without this the model sometimes copies its
# shape and pads the wide page with blank bars.
FILL_FRAME = (
    "Fill the entire wide 4:3 landscape frame edge to edge with the scene: "
    "no borders, frames, white or gray margins, letterboxing or split panels."
)

NO_TEXT = (
    "Do not draw any text, letters, words, numbers, captions, signs, logos, "
    "speech bubbles or watermarks anywhere in the image."
)

# Rate limited / server busy: worth waiting and trying again.
RETRYABLE_CODES = {429, 500, 503, 504}
ATTEMPTS = 3
RETRY_WAIT_SECONDS = 4  # Doubled after each failed attempt.

# FAKE_IMAGES=1 (in .env, never on Render) swaps every Gemini call for a
# placeholder picture, so the app can be clicked through for free.
FAKE_IMAGES = os.environ.get("FAKE_IMAGES") == "1"
# Seconds each fake picture takes (plus up to half again at random), so the
# progress page and parallel drawing can be watched in test mode.
FAKE_SECONDS = float(os.environ.get("FAKE_SECONDS", "4"))

_client: genai.Client | None = None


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
    """One generate_content call, retried on rate limits and server errors."""
    wait = RETRY_WAIT_SECONDS
    for attempt in range(1, ATTEMPTS + 1):
        try:
            return _get_client().models.generate_content(
                model=model, contents=contents, config=config
            )
        except errors.APIError as exc:
            if exc.code not in RETRYABLE_CODES:
                raise
            if attempt == ATTEMPTS:
                raise RuntimeError(
                    "Gemini is busy right now (rate limit or server overload, "
                    f"code {exc.code}). Wait a minute, then press Redraw."
                ) from exc
            time.sleep(wait)
            wait *= 2


def _call_model(
    prompt: str, *images: Image.Image, aspect_ratio: str = ASPECT_RATIO
) -> tuple[str, bytes]:
    """Send one prompt + reference images, return (mime_type, image_bytes)."""
    if FAKE_IMAGES:
        time.sleep(FAKE_SECONDS * random.uniform(1, 1.5))
        return _placeholder(aspect_ratio)
    response = _generate(
        MODEL,
        [prompt, *images],
        types.GenerateContentConfig(
            response_modalities=["IMAGE"],
            image_config=types.ImageConfig(aspect_ratio=aspect_ratio),
        ),
    )

    # A blocked request can come back with no candidates or no content at all.
    candidate = response.candidates[0] if response.candidates else None
    parts = candidate.content.parts if candidate and candidate.content else None
    for part in parts or []:
        if part.inline_data is not None:
            return part.inline_data.mime_type, part.inline_data.data

    raise RuntimeError(
        "Gemini returned no image (likely blocked by a safety filter). "
        f"Text response: {response.text!r}"
    )


def _placeholder(aspect_ratio: str) -> tuple[str, bytes]:
    """A plain test picture in the requested shape, for FAKE_IMAGES mode."""
    w, h = (int(n) for n in aspect_ratio.split(":"))
    size = (1152, 864) if w > h else (864, 1152)
    image = Image.new("RGB", size, (150, 190, 140))
    sky = Image.linear_gradient("L").resize(size).point(lambda v: 255 - v)
    image.paste((120, 180, 230), mask=sky)
    out = BytesIO()
    image.save(out, "PNG")
    return "image/png", out.getvalue()


def _is_blank_strip(strip: Image.Image) -> bool:
    """A padding bar: flat (almost no variation) and a light, colorless gray
    or white. Real sky has texture or color, so it doesn't match."""
    stat = ImageStat.Stat(strip)
    r, g, b = stat.mean
    return (
        max(stat.stddev) < 6
        and min(r, g, b) > 170
        and max(r, g, b) - min(r, g, b) < 14
    )


def _trim_bars(image: Image.Image) -> Image.Image:
    """Crop off blank bars from each edge, never more than half the image."""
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


def _fit_page(image: Image.Image) -> Image.Image:
    """Make the picture exactly 4:3. Close to 4:3: crop the overflow. Far
    off: center it whole over a blurred, enlarged copy of itself, rather than
    cropping away heads or leaving blank space."""
    w, h = image.size
    if abs((w / h) / PAGE_ASPECT - 1) < 0.12:
        if w / h > PAGE_ASPECT:
            new_w = round(h * PAGE_ASPECT)
            return image.crop(((w - new_w) // 2, 0, (w - new_w) // 2 + new_w, h))
        new_h = round(w / PAGE_ASPECT)
        return image.crop((0, (h - new_h) // 2, w, (h - new_h) // 2 + new_h))

    out_w = max(w, round(h * PAGE_ASPECT))
    size = (out_w, round(out_w / PAGE_ASPECT))
    backdrop = ImageOps.fit(image, size).filter(ImageFilter.GaussianBlur(40))
    backdrop = ImageEnhance.Brightness(backdrop).enhance(0.85)
    image = ImageOps.contain(image, size)
    backdrop.paste(image, ((size[0] - image.width) // 2, (size[1] - image.height) // 2))
    return backdrop


def _draw_page(prompt: str, *images: Image.Image) -> tuple[str, bytes]:
    """Generate one page image and return it as an exactly-4:3 PNG."""
    best, best_blank = None, 1.0
    for _ in range(2):
        _, data = _call_model(prompt, *images)
        raw = Image.open(BytesIO(data)).convert("RGB")
        trimmed = _trim_bars(raw)
        blank = 1 - (trimmed.width * trimmed.height) / (raw.width * raw.height)
        if blank < best_blank:
            best, best_blank = trimmed, blank
        if blank <= MAX_BLANK_SHARE:
            break

    out = BytesIO()
    _fit_page(best).save(out, "PNG")
    return "image/png", out.getvalue()


def make_reference(
    photo_bytes: bytes, style: str, *, outfit: str, accessory: str
) -> tuple[str, bytes]:
    photo = load_image(photo_bytes)

    accessory_text = f", with {accessory}" if accessory else ""
    prompt = (
        "Create a character reference image of the child in this photo as "
        "Jack, the hero of a Jack and the Beanstalk picture book.\n"
        f"Art style: {style}\n"
        f"Identity: {IDENTITY}\n"
        f"Clothes: {outfit}{accessory_text}.\n"
        "Pose: full body from head to feet, standing, facing the viewer, arms "
        "relaxed, a friendly natural smile, evenly front-lit, on a plain "
        f"light-gray background. {PROPORTIONS} Render the face crisply, in "
        f"high detail.\n{NO_TEXT}"
    )
    return _call_model(prompt, photo, aspect_ratio="3:4")


def render_page(
    reference_bytes: bytes, photo_bytes: bytes, page: Page, style: str
) -> tuple[str, bytes]:
    reference = load_image(reference_bytes)
    photo = load_image(photo_bytes)

    cast = "\n".join(f"- {CAST[key]}" for key in page.cast)
    cast_text = f"Other characters:\n{cast}\n" if cast else ""
    where = "the front cover" if page.number == 0 else f"page {page.number}"
    prompt = (
        f"Full-bleed illustration for {where} of a children's "
        "picture book of Jack and the Beanstalk.\n"
        f"Art style: {style}\n"
        "Jack: the child shown in both images. The first image is the "
        "character reference: match its art style, hair and exactly the same "
        "clothes - do not redesign the character or change the outfit. The "
        "second image is a real photo of the same child: use it for the "
        f"face. {IDENTITY} {PROPORTIONS}\n"
        f"{cast_text}"
        f"Scene: {page.scene}\n"
        f"Jack on this page: {page.jack}\n"
        f"Light and palette: {page.light}\n"
        f"Text space: {page.text_zone_prompt} Story text will be added "
        "there later, so keep every face out of that area.\n"
        f"Framing: {FILL_FRAME}\n"
        f"{NO_TEXT}"
    )
    return _draw_page(prompt, reference, photo)


def edit_page(
    page_bytes: bytes,
    reference_bytes: bytes,
    photo_bytes: bytes,
    style: str,
    instruction: str,
) -> tuple[str, bytes]:
    page_image = load_image(page_bytes)
    reference = load_image(reference_bytes)
    photo = load_image(photo_bytes)

    prompt = (
        "Edit the first image. Change only this: "
        f"{instruction.rstrip('.')}.\n"
        "Keep everything else exactly as it is - composition, camera, "
        f"lighting, palette, background and the empty text area. Art style: "
        f"{style} Jack must still match the character reference (second "
        "image) in hair and clothes, and the real child in the photo (third "
        f"image) in the face.\n{FILL_FRAME}\n{NO_TEXT}"
    )
    return _draw_page(prompt, page_image, reference, photo)


def _boxes(items) -> list[tuple[float, float, float, float]]:
    boxes = []
    for item in items or []:
        y0, x0, y1, x1 = (min(max(v / 1000, 0.0), 1.0) for v in item["box_2d"])
        boxes.append((y0, x0, y1, x1))
    return boxes


def inspect_page(image_bytes: bytes) -> dict:
    """Look at a finished page with a fast text model. Returns
    {"faces": [...], "text": [...], "beans": n}: boxes (top, left, bottom,
    right), as fractions of the image, around every face or head and around
    any lettering the model drew despite being told not to - so the story
    text can avoid both - and how many beans are in the picture."""
    prompt = (
        "Look carefully at this illustration and return JSON with three lists:\n"
        '- "faces": every face or head of a person or animal, including small '
        "ones in the background and heads seen from behind.\n"
        '- "beans": every single bean or seed visible anywhere, whether in a '
        "hand, in the air or on the ground. List each bean separately, even "
        "if they are close together.\n"
        '- "text": every patch of written letters, words, numbers or signs '
        "drawn in the picture (not shapes or patterns that merely look like "
        "writing).\n"
        'Each item is {"box_2d": [ymin, xmin, ymax, xmax]} on a 0-1000 scale. '
        "Use [] when there are none."
    )
    if FAKE_IMAGES:
        return {"faces": [], "text": [], "beans": None}
    response = _generate(
        DETECT_MODEL,
        [prompt, load_image(image_bytes)],
        types.GenerateContentConfig(response_mime_type="application/json"),
    )
    found = json.loads(response.text or "{}")
    return {
        "faces": _boxes(found.get("faces")),
        "text": _boxes(found.get("text")),
        "beans": len(found.get("beans") or []),
    }

