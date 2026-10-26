"""
Wraps the three kinds of calls this app makes to Gemini 2.5 Flash Image:

1. make_reference() - turn the uploaded photo into one full-body character
   reference of the child as Jack. This image is the single source of truth
   for the child's face and clothes for the whole book.
2. render_page()    - draw one storyboard page, passing that same reference
   image and the same STYLE string every time.
3. edit_page()      - change one thing on an already-drawn page instead of
   regenerating it, so everything else on the page stays put.

The model never draws the story text: every prompt asks for no lettering,
and the PDF layer adds the text afterwards.

Each function makes exactly one API call. No retries, no loops.
"""

import os
from io import BytesIO

from google import genai
from google.genai import types
from PIL import Image

from story import CAST, STYLE, Page

MODEL = "gemini-2.5-flash-image"
ASPECT_RATIO = "4:3"

NO_TEXT = (
    "Do not draw any text, letters, words, numbers, captions, signs, logos, "
    "speech bubbles or watermarks anywhere in the image."
)

_client: genai.Client | None = None


def _get_client() -> genai.Client:
    global _client
    if _client is None:
        api_key = os.environ.get("GEMINI_API_KEY")
        if not api_key:
            raise RuntimeError("GEMINI_API_KEY is not set")
        _client = genai.Client(api_key=api_key)
    return _client


def _call_model(
    prompt: str, *images: Image.Image, aspect_ratio: str = ASPECT_RATIO
) -> tuple[str, bytes]:
    """Send one prompt + reference images, return (mime_type, image_bytes)."""
    response = _get_client().models.generate_content(
        model=MODEL,
        contents=[prompt, *images],
        config=types.GenerateContentConfig(
            response_modalities=["IMAGE"],
            image_config=types.ImageConfig(aspect_ratio=aspect_ratio),
        ),
    )

    for part in response.candidates[0].content.parts:
        if part.inline_data is not None:
            return part.inline_data.mime_type, part.inline_data.data

    raise RuntimeError(
        "Gemini returned no image (likely blocked by a safety filter). "
        f"Text response: {response.text!r}"
    )


def make_reference(photo_bytes: bytes, *, outfit: str, accessory: str) -> tuple[str, bytes]:
    photo = Image.open(BytesIO(photo_bytes))

    accessory_text = f", with {accessory}" if accessory else ""
    prompt = (
        "Create a character reference image of the child in this photo as "
        "Jack, the hero of a Jack and the Beanstalk picture book.\n"
        f"Art style: {STYLE}\n"
        "Identity: keep the child's exact facial identity - face shape, eye "
        "shape and color, nose, mouth, skin tone, hairstyle and hair color, "
        "and any distinguishing features such as glasses or freckles. Change "
        "only the art style, never the identity or apparent age.\n"
        f"Clothes: {outfit}{accessory_text}.\n"
        "Pose: full body, standing, facing the viewer, arms relaxed, a "
        "friendly neutral expression, evenly front-lit, on a plain light-gray "
        f"background.\n{NO_TEXT}"
    )
    return _call_model(prompt, photo, aspect_ratio="3:4")


def render_page(reference_bytes: bytes, page: Page) -> tuple[str, bytes]:
    reference = Image.open(BytesIO(reference_bytes))

    cast = "\n".join(f"- {CAST[key]}" for key in page.cast)
    cast_text = f"Other characters:\n{cast}\n" if cast else ""
    prompt = (
        f"Full-bleed illustration for page {page.number} of a children's "
        "picture book of Jack and the Beanstalk.\n"
        f"Art style: {STYLE}\n"
        "Jack: the child in the reference image. Same face, same hair, same "
        "skin tone and exactly the same clothes as the reference - do not "
        "redesign the character or change the outfit.\n"
        f"{cast_text}"
        f"Scene: {page.scene}\n"
        f"Jack on this page: {page.jack}\n"
        f"Light and palette: {page.light}\n"
        f"Text space: {page.text_zone_prompt} Story text will be added "
        "there later.\n"
        f"{NO_TEXT}"
    )
    return _call_model(prompt, reference)


def edit_page(page_bytes: bytes, reference_bytes: bytes, instruction: str) -> tuple[str, bytes]:
    page_image = Image.open(BytesIO(page_bytes))
    reference = Image.open(BytesIO(reference_bytes))

    prompt = (
        "Edit the first image. Change only this: "
        f"{instruction.rstrip('.')}.\n"
        "Keep everything else exactly as it is - composition, camera, "
        f"lighting, palette, background and the empty text area. Art style: "
        f"{STYLE} Jack must still match the character in the second image: "
        f"same face, hair and clothes.\n{NO_TEXT}"
    )
    return _call_model(prompt, page_image, reference)
