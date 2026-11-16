"""
The one 20-page template both stories are poured into.

Each slot fixes, for its page number: how the page is laid out, the shape
the art is drawn at, and where the story text is allowed to go. A story
supplies only words and a scene for each slot, so Jack and the Beanstalk and
Little Red Riding Hood get the same rhythm of layouts, the same art shapes
and the same text rules. That's what keeps quality the same across both.

Layouts (page is 11 x 8.25 in, landscape):

    full     Art covers the whole page. Text sits on the art, in one of the
             slot's allowed zones, wherever layout.place() finds it clear of
             faces and anything the page needs you to see.
    split    Art fills one side (art_side), text gets the other side on
             plain paper. Text can never touch the art.
    framed   Art across the top, a band of plain paper below for the text.

Every page is one of these; the cover and the About Me back page are drawn
separately (see book.py).
"""

from dataclasses import dataclass

PAGE_W_IN, PAGE_H_IN = 11.0, 8.25

# Art box per layout, as fractions of the page (left, top, width, height),
# and the aspect ratio the image model draws it at.
ART_BOXES = {
    "full": (0.0, 0.0, 1.0, 1.0),
    "split-left": (0.0, 0.0, 0.58, 1.0),   # art on the left, text right
    "split-right": (0.42, 0.0, 0.58, 1.0),  # art on the right, text left
    "framed": (0.0, 0.0, 1.0, 0.75),
}
ASPECTS = {"full": "4:3", "split-left": "3:4", "split-right": "3:4", "framed": "16:9"}

# Where text may go on a full page, top to bottom, as a fraction of page
# height: the band the text block's center must fall in.
ZONES = {"top": (0.0, 0.36), "middle": (0.32, 0.68), "bottom": (0.64, 1.0)}

# What the image model is told to leave quiet, per preferred zone, so that a
# clear spot usually exists. layout.place() still checks the real picture.
# "Simple and uncluttered" alone made the model paint a flat strip of color
# (7 of the first 40 scenes), so each asks for a calm part of the same scene.
QUIET = {
    "top": "Keep the characters' faces out of the top third; let it be a calm, softly detailed part of "
           "the same scene (sky, foliage or wall) that continues naturally into the rest.",
    "bottom": "Keep the characters' faces out of the bottom third; let it be a calm, softly detailed part "
              "of the same scene (ground, floor or grass) that continues naturally into the rest.",
    "middle": "Keep the characters toward the left and right edges, so the middle of the scene is calm "
              "and has no faces in it.",
}


@dataclass(frozen=True)
class Slot:
    number: int
    layout: str                 # full | split-left | split-right | framed
    zones: tuple[str, ...] = ()  # full pages: allowed text zones, preferred first

    @property
    def aspect(self) -> str:
        return ASPECTS[self.layout]

    @property
    def art_box(self) -> tuple[float, float, float, float]:
        return ART_BOXES[self.layout]

    @property
    def quiet_prompt(self) -> str:
        if self.layout != "full":
            return "Fill the whole frame with the scene; the story text goes on a separate panel."
        return QUIET[self.zones[0]]


def _full(n, *zones):
    return Slot(n, "full", zones)


SLOTS: tuple[Slot, ...] = (
    _full(1, "bottom", "top"),
    Slot(2, "split-left"),
    _full(3, "top", "bottom", "middle"),
    Slot(4, "framed"),
    _full(5, "bottom", "top"),
    Slot(6, "split-right"),
    _full(7, "top", "middle", "bottom"),
    _full(8, "bottom", "top", "middle"),
    Slot(9, "framed"),
    Slot(10, "split-left"),
    _full(11, "top", "bottom"),
    _full(12, "bottom", "top", "middle"),
    Slot(13, "framed"),
    Slot(14, "split-right"),
    _full(15, "top", "bottom", "middle"),
    _full(16, "bottom", "top"),
    Slot(17, "framed"),
    Slot(18, "split-left"),
    _full(19, "top", "middle", "bottom"),
    _full(20, "bottom", "top", "middle"),
)
assert [s.number for s in SLOTS] == list(range(1, 21))


def slot(number: int) -> Slot:
    return SLOTS[number - 1]
