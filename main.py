import base64

from dotenv import load_dotenv

load_dotenv()

from fastapi import FastAPI, Form, Request, UploadFile
from fastapi.responses import HTMLResponse
from fastapi.staticfiles import StaticFiles
from fastapi.templating import Jinja2Templates

import imagegen

app = FastAPI()
app.mount("/static", StaticFiles(directory="static"), name="static")
templates = Jinja2Templates(directory="templates")

# Art style -> emoji shown on its picker tile.
STYLES = {
    "comic book": "💥",
    "Pixar-style 3D": "🎬",
    "anime": "🌸",
    "storybook watercolor": "🎨",
}

# Customization groups shown on the form. Each option maps a short label
# (what the user sees and submits) to the phrase inserted into the prompt.
# The first choice is the default. Only these exact labels are accepted.
CHARACTER_OPTIONS = [
    {
        "name": "outfit",
        "label": "Outfit",
        "choices": {
            "Farm clothes": "simple rustic medieval clothing like a folk-tale farmhand",
            "Knight": "shining knight's armor with a small tunic over it",
            "Royalty": "an elegant royal outfit with a small golden crown",
            "Wizard": "a flowing starry wizard's robe",
            "Explorer": "a rugged explorer's outfit with boots and a rope coiled at the hip",
            "My own clothes": "the same clothes they are wearing in the photo",
        },
    },
    {
        "name": "expression",
        "label": "Expression",
        "choices": {
            "Cheerful": "a big cheerful smile",
            "Determined": "a determined, brave look",
            "Amazed": "a wide-eyed amazed look",
            "Mischievous": "a playful, mischievous grin",
            "Calm": "a calm, gentle expression",
        },
    },
    {
        "name": "accessory",
        "label": "Accessory",
        "choices": {
            "None": "",
            "Feathered hat": "a jaunty hat with a feather",
            "Cape": "a flowing cape",
            "Satchel": "a leather satchel bag",
            "Flower crown": "a crown of wildflowers",
            "Scarf": "a cozy knitted scarf",
        },
    },
]

SCENE_OPTIONS = [
    {
        "name": "time_of_day",
        "label": "Time of day",
        "choices": {
            "Sunny morning": "on a bright sunny morning",
            "Golden sunset": "at golden-hour sunset with warm glowing light",
            "Starry night": "at night under a sky full of stars and a big moon",
            "Misty dawn": "at dawn with soft mist drifting across the land",
        },
    },
    {
        "name": "season",
        "label": "Season",
        "choices": {
            "Spring": "in spring, with fresh green fields and blossoms",
            "Summer": "in high summer, lush and green",
            "Autumn": "in autumn, with orange and red leaves",
            "Winter": "in winter, with a light dusting of snow",
        },
    },
    {
        "name": "mood",
        "label": "Color mood",
        "choices": {
            "Bright & vibrant": "bright, vibrant, saturated colors",
            "Soft pastel": "soft pastel colors",
            "Cozy & warm": "cozy, warm earthy tones",
            "Epic & dramatic": "dramatic, high-contrast cinematic lighting",
        },
    },
    {
        "name": "framing",
        "label": "Camera",
        "choices": {
            "Balanced": "a balanced medium shot",
            "Wide & epic": "a wide, epic shot showing lots of the landscape",
            "Close-up": "a closer shot focused on the character",
            "Looking up": "a low angle looking up, emphasizing height and scale",
        },
    },
]

EXTRA_DETAILS_MAX = 200

# The two fixed scenes this assignment asks for. The caption shown under
# each generated image is exactly this text - the scene spec sent to the model.
SCENES = [
    "Jack is planting the seeds.",
    "Jack is climbing the beanstalk.",
]


def _data_url(mime_type: str, data: bytes) -> str:
    encoded = base64.b64encode(data).decode()
    return f"data:{mime_type};base64,{encoded}"


def _pick(group: dict, submitted: str | None) -> tuple[str, str]:
    """Return (label, prompt phrase), falling back to the default choice."""
    choices = group["choices"]
    label = submitted if submitted in choices else next(iter(choices))
    return label, choices[label]


def _form_context(**extra) -> dict:
    return {
        "styles": STYLES,
        "character_options": CHARACTER_OPTIONS,
        "scene_options": SCENE_OPTIONS,
        "extra_max": EXTRA_DETAILS_MAX,
        **extra,
    }


@app.get("/", response_class=HTMLResponse)
def index(request: Request):
    return templates.TemplateResponse(request, "index.html", _form_context())


@app.post("/generate", response_class=HTMLResponse)
async def generate(request: Request, photo: UploadFile, style: str = Form(...)):
    form = await request.form()
    if style not in STYLES:
        style = next(iter(STYLES))

    picked = {
        group["name"]: _pick(group, form.get(group["name"]))
        for group in CHARACTER_OPTIONS + SCENE_OPTIONS
    }
    phrases = {name: phrase for name, (_, phrase) in picked.items()}
    extra = str(form.get("extra", "")).strip()[:EXTRA_DETAILS_MAX]

    # Chips summarizing the user's choices on the result page.
    summary = [STYLES[style] + " " + style] + [
        label for name, (label, _) in picked.items()
        if not (name == "accessory" and label == "None")
    ]

    photo_bytes = await photo.read()

    try:
        cartoon_mime, cartoon_bytes = imagegen.cartoonify(
            photo_bytes,
            style,
            outfit=phrases["outfit"],
            expression=phrases["expression"],
            accessory=phrases["accessory"],
        )
    except Exception as exc:
        return templates.TemplateResponse(
            request, "index.html", _form_context(error=str(exc))
        )

    scenes = []
    for caption in SCENES:
        try:
            mime, data = imagegen.place_in_scene(
                cartoon_bytes,
                caption,
                style,
                expression=phrases["expression"],
                time_of_day=phrases["time_of_day"],
                season=phrases["season"],
                mood=phrases["mood"],
                framing=phrases["framing"],
                extra=extra,
            )
            scenes.append({"caption": caption, "image": _data_url(mime, data)})
        except Exception as exc:
            scenes.append({"caption": caption, "error": str(exc)})

    return templates.TemplateResponse(
        request,
        "result.html",
        {
            "cartoon_image": _data_url(cartoon_mime, cartoon_bytes),
            "scenes": scenes,
            "summary": summary,
            "extra": extra,
        },
    )
