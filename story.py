"""
The book, as data. Everything the image model sees about the story comes
from here, so the wording stays identical from call to call.

The style is picked once per book from STYLES, and that exact string is then
pasted verbatim into every prompt for the book - never reworded mid-book, or
the look drifts. The CAST descriptions are fixed the same way.

To add a page (page 4, the beanstalk at dawn, is sketched below), append a
Page and raise BUILD_PAGES. Nothing else needs to change.
"""

from dataclasses import dataclass

# Label -> (emoji for the picker, the style string sent to the model).
# The first one is the default: the house style for the book.
STYLES = {
    "3D animated": (
        "🎬",
        "Modern 3D animated feature - rounded forms, large expressive eyes, "
        "soft rim light.",
    ),
    "Storybook watercolor": (
        "🎨",
        "Classic storybook watercolor - soft washes, visible paper texture, "
        "gentle ink outlines, warm muted colors.",
    ),
    "Comic book": (
        "💥",
        "Bold comic book art - clean black ink outlines, flat bright colors, "
        "halftone shading, dynamic lighting.",
    ),
    "Anime": (
        "🌸",
        "Hand-drawn anime feature film - clean line art, cel shading, "
        "detailed eyes, painterly backgrounds.",
    ),
}
DEFAULT_STYLE = next(iter(STYLES))

# The five magic beans, described the same way on every page they appear in.
# Naming each one once gives the model a count to follow; "five beans" alone
# often comes back as eight.
BEANS = (
    "exactly five beans and no others anywhere in the picture: one red, one "
    "blue, one gold, one purple and one green"
)

# Recurring characters, described the same way on every page they appear in.
CAST = {
    "mother": (
        "Jack's mother: a kind, tired-looking woman in her thirties with a "
        "family resemblance to Jack (similar skin tone and hair color), hair "
        "tied back in a loose bun, wearing a patched sage-green dress and a "
        "cream apron."
    ),
    "cow": (
        "Milky-White: a thin, gentle white dairy cow with one brown patch "
        "over her left eye and a frayed rope halter."
    ),
    "old_man": (
        "the old man: a small, twinkly-eyed stranger with a long white beard, "
        "a battered brown hat and a patched purple cloak."
    ),
}


@dataclass(frozen=True)
class Page:
    number: int
    text: str            # Drawn in the PDF layer, never by the image model.
    scene: str           # What is happening and where.
    cast: tuple[str, ...]  # Keys into CAST.
    jack: str            # Jack's pose, view and expression on this page.
    light: str           # Lighting and palette.
    text_zone: str       # "top" or "bottom": where the text goes on the page.
    text_zone_prompt: str  # How to keep that zone clear, in the model's words.
    dark: bool = False   # Light text on dark art instead of dark on light.
    beans: int = 0       # Beans the story says are in the picture; checked after drawing.


PAGES = [
    Page(
        number=1,
        text="Jack and his mother had nothing left to sell but Milky-White.",
        scene=(
            "A bare, poor cottage kitchen: an open, empty cupboard, an empty "
            "bowl on a worn wooden table. Jack stands facing his mother. "
            "Through the open cottage door behind them, Milky-White is "
            "visible standing in the yard."
        ),
        cast=("mother", "cow"),
        jack=(
            "Full face toward the viewer, front-lit so the face is clear and "
            "evenly lit, eyes turned toward his mother, a worried expression."
        ),
        light=(
            "Soft daylight from the doorway and a front fill light, warm "
            "muted browns and creams."
        ),
        text_zone="bottom",
        text_zone_prompt=(
            "Keep the lower third of the image quiet: plain wooden floor "
            "boards, no characters, objects or detail there."
        ),
    ),
    Page(
        number=2,
        text="Five magic beans, said the old man. For one cow.",
        scene=(
            "A dirt road winding to market through green fields. The old man "
            f"holds out his open palm with {BEANS}, shiny and clearly "
            "separate. Jack holds Milky-White's rope."
        ),
        cast=("old_man", "cow"),
        jack=(
            "Three-quarter view, looking down at the beans with curious, "
            "wide eyes."
        ),
        light="Bright late-morning sun, fresh greens and warm earth tones.",
        text_zone="top",
        text_zone_prompt=(
            "The top quarter of the image is open, clear pale-blue sky with "
            "at most a few faint clouds: no birds, branches or detail there."
        ),
        beans=5,
    ),
    Page(
        number=3,
        text="Beans! she cried. And out the window they went.",
        scene=(
            "Outside the cottage at dusk. Jack's mother leans out of a lit "
            f"upstairs window, angrily throwing {BEANS}. They scatter, well "
            "apart, through the air into the garden below. Jack stands in "
            "the cottage doorway, watching."
        ),
        cast=("mother",),
        jack=(
            "Small in the frame, standing in the lit doorway, watching the "
            "beans fly, a sheepish, sad expression."
        ),
        light=(
            "Dusk: a deep blue-violet sky, warm orange glow from the window "
            "and doorway. A noticeably darker palette than daytime."
        ),
        text_zone="bottom",
        text_zone_prompt=(
            "The bottom quarter of the image is dark, shadowed grass with no "
            "characters, beans or detail there."
        ),
        dark=True,
        beans=5,
    ),
    # Not built yet. Kept here so the data model is proven to fit it.
    Page(
        number=4,
        text="In the morning, a beanstalk had grown right up into the sky.",
        scene=(
            "The cottage garden at dawn. A gigantic beanstalk has grown from "
            "where the beans landed, twisting up past the clouds. Jack stands "
            "at its base, looking up."
        ),
        cast=(),
        jack="Seen from behind and slightly to the side, head tipped back in awe.",
        light="Dawn: pink and gold sky, long soft shadows, mist on the grass.",
        text_zone="bottom",
        text_zone_prompt=(
            "Keep the bottom quarter quiet: misty grass with no detail."
        ),
    ),
]

# The front cover. Its art is generated like a page (number 0); the title
# and the child's name are drawn on top of it by the PDF layer and the page.
TITLE = "Jack and the Beanstalk"

COVER = Page(
    number=0,
    text=TITLE,
    scene=(
        "The front cover of the book. Jack stands in a cottage garden at the "
        "foot of an enormous, twisting green beanstalk with huge leaves, "
        "which rises up the right side of the picture and disappears into "
        "the clouds. Milky-White peeks out from behind the garden fence."
    ),
    cast=("cow",),
    jack=(
        "Facing the viewer in three-quarter view, standing confidently with "
        "one hand on the beanstalk, a bright, adventurous smile. Large enough "
        "in the frame that the face is clear."
    ),
    light="Golden morning light, rich saturated greens and a warm blue sky.",
    text_zone="top",
    text_zone_prompt=(
        "The top third of the image, left of the beanstalk and across the "
        "center, is open, softly clouded sky with no leaves, birds or detail: "
        "the book's title goes there."
    ),
)

# How many of PAGES the app actually generates.
BUILD_PAGES = 3


def pages_to_build() -> list[Page]:
    return PAGES[:BUILD_PAGES]
