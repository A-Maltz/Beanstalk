"""
Wraps the three kinds of calls this app makes to Gemini 2.5 Flash Image:

1. make_reference() - turn the uploaded photo into one full-body character
   reference of the child as Jack. This image is the single source of truth
   for the child's clothes and look for the whole book.
2. render_page()    - draw one storyboard page, passing that same reference
   image, the original photo (so the face stays the child's, not a generic
   cartoon's) and the book's style string, unchanged, every time.
3. edit_page()      - change one thing on an already-drawn page instead of
   regenerating it, so everything else on the page stays put.

The model never draws the story text: every prompt asks for no lettering,
and the PDF layer adds the text afterwards.

Each function makes one API call, retried only when Gemini says it is rate
limited or temporarily unavailable. Safety blocks are never retried: the same
prompt would just be blocked again.
"""

import os
import time
from io import BytesIO

from google import genai
from google.genai import errors, types
from PIL import Image, ImageOps

from story import CAST, Page

MODEL = "gemini-2.5-flash-image"
ASPECT_RATIO = "4:3"

# Longest side of images sent to the model. Phone photos are far bigger than
# the model needs, and bigger uploads only make the call slower.
MAX_INPUT_SIDE = 1536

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

NO_TEXT = (
    "Do not draw any text, letters, words, numbers, captions, signs, logos, "
    "speech bubbles or watermarks anywhere in the image."
)

# Rate limited / server busy: worth waiting and trying again.
RETRYABLE_CODES = {429, 500, 503, 504}
ATTEMPTS = 3
RETRY_WAIT_SECONDS = 4  # Doubled after each failed attempt.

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


def _call_model(
    prompt: str, *images: Image.Image, aspect_ratio: str = ASPECT_RATIO
) -> tuple[str, bytes]:
    """Send one prompt + reference images, return (mime_type, image_bytes)."""
    wait = RETRY_WAIT_SECONDS
    for attempt in range(1, ATTEMPTS + 1):
        try:
            response = _get_client().models.generate_content(
                model=MODEL,
                contents=[prompt, *images],
                config=types.GenerateContentConfig(
                    response_modalities=["IMAGE"],
                    image_config=types.ImageConfig(aspect_ratio=aspect_ratio),
                ),
            )
            break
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
        "there later.\n"
        f"{NO_TEXT}"
    )
    return _call_model(prompt, reference, photo)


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
        f"image) in the face.\n{NO_TEXT}"
    )
    return _call_model(prompt, page_image, reference, photo)
