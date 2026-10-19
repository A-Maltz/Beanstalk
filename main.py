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

STYLES = ["comic book", "Pixar-style 3D", "anime", "storybook watercolor"]

# The two fixed scenes this assignment asks for. The caption shown under
# each generated image is exactly this text - the scene spec sent to the model.
SCENES = [
    "Jack is planting the seeds.",
    "Jack is climbing the beanstalk.",
]


def _data_url(mime_type: str, data: bytes) -> str:
    encoded = base64.b64encode(data).decode()
    return f"data:{mime_type};base64,{encoded}"


@app.get("/", response_class=HTMLResponse)
def index(request: Request):
    return templates.TemplateResponse(request, "index.html", {"styles": STYLES})


@app.post("/generate", response_class=HTMLResponse)
async def generate(request: Request, photo: UploadFile, style: str = Form(...)):
    photo_bytes = await photo.read()

    try:
        cartoon_mime, cartoon_bytes = imagegen.cartoonify(photo_bytes, style)
    except Exception as exc:
        return templates.TemplateResponse(
            request,
            "index.html",
            {"styles": STYLES, "error": str(exc)},
        )

    scenes = []
    for caption in SCENES:
        try:
            mime, data = imagegen.place_in_scene(cartoon_bytes, caption, style)
            scenes.append({"caption": caption, "image": _data_url(mime, data)})
        except Exception as exc:
            scenes.append({"caption": caption, "error": str(exc)})

    return templates.TemplateResponse(
        request,
        "result.html",
        {
            "cartoon_image": _data_url(cartoon_mime, cartoon_bytes),
            "scenes": scenes,
        },
    )
