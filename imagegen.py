"""
Wraps the two kinds of calls this app makes to Gemini 2.5 Flash Image:

1. cartoonify()   - turn the uploaded photo into a cartoon portrait.
2. place_in_scene() - take that cartoon portrait and redraw it inside a
   Jack and the Beanstalk scene, reusing it as the reference image so the
   character stays the same person across both scenes.

Each function makes exactly one API call. No retries, no loops.
"""

import os
from io import BytesIO

from google import genai
from PIL import Image

MODEL = "gemini-2.5-flash-image"

_client: genai.Client | None = None


def _get_client() -> genai.Client:
    global _client
    if _client is None:
        api_key = os.environ.get("GEMINI_API_KEY")
        if not api_key:
            raise RuntimeError("GEMINI_API_KEY is not set")
        _client = genai.Client(api_key=api_key)
    return _client


def _call_model(prompt: str, reference_image: Image.Image) -> tuple[str, bytes]:
    """Send one prompt + one reference image, return (mime_type, image_bytes)."""
    response = _get_client().models.generate_content(
        model=MODEL,
        contents=[prompt, reference_image],
    )

    for part in response.candidates[0].content.parts:
        if part.inline_data is not None:
            return part.inline_data.mime_type, part.inline_data.data

    raise RuntimeError(
        "Gemini returned no image (likely blocked by a safety filter). "
        f"Text response: {response.text!r}"
    )


def cartoonify(
    photo_bytes: bytes,
    style: str,
    *,
    outfit: str,
    expression: str,
    accessory: str,
) -> tuple[str, bytes]:
    image = Image.open(BytesIO(photo_bytes))

    accessory_text = f", with {accessory}" if accessory else ""
    prompt = (
        f"Redraw the person in this photo as a {style} cartoon character. "
        "Keep their exact facial identity: face shape, eye shape and color, "
        "nose, mouth, skin tone, hairstyle and hair color, and any "
        "distinguishing features such as glasses or facial hair must all "
        "stay clearly recognizable as this same person. Change only the "
        "art style, never the identity. Show them from the chest up, "
        f"facing forward, with {expression}, on a plain light-gray "
        f"background, wearing {outfit}{accessory_text}, as a hero from a "
        "folk tale. No text, no watermark."
    )

    return _call_model(prompt, image)


def place_in_scene(
    cartoon_bytes: bytes,
    scene_caption: str,
    style: str,
    *,
    expression: str,
    time_of_day: str,
    season: str,
    mood: str,
    framing: str,
    extra: str = "",
) -> tuple[str, bytes]:
    cartoon_image = Image.open(BytesIO(cartoon_bytes))

    extra_text = f" Additional details requested by the user: {extra.rstrip('.')}." if extra else ""
    prompt = (
        "This reference image shows a cartoon character. Using that exact "
        "character - same face, same hairstyle, same clothing, same "
        f"{style} art style - draw a full illustration from the story Jack "
        f"and the Beanstalk showing: {scene_caption} The character's "
        "identity and outfit must match the reference image exactly, and "
        f"they have {expression}. Set the scene {time_of_day}, {season}. "
        f"Use {mood}, composed as {framing}. The scene must clearly and "
        "unmistakably depict the action described."
        f"{extra_text} Full illustrated background, no text, no watermark."
    )

    return _call_model(prompt, cartoon_image)
