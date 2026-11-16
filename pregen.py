"""
Draw everything that comes before any book, once, into the database:

1. The character bible for each story: the hero stand-in first, then every
   other character, matched to the stand-in's style.
2. All 20 scenes of each story, with the stand-in and the cast drawn from
   their bible pictures. Each scene is checked like a book page and drawn
   up to 3 times; the best attempt is kept.

    python pregen.py                  # whatever is missing, both stories
    python pregen.py --story red      # one story
    python pregen.py --redo 4,11      # redraw these pages (all stories given)
    python pregen.py --redo-bible     # redraw the bible too (then redo scenes)

Uses DATABASE_URL from .env, so run it against the same database the live
site uses. FAKE_IMAGES=1 fills everything with placeholders for free.
"""

import argparse
import logging
import time
from concurrent.futures import ThreadPoolExecutor
from io import BytesIO

from dotenv import load_dotenv

load_dotenv()

from PIL import Image
from sqlalchemy import select

import db
import imagegen
from stories import STORIES, Story

log = logging.getLogger("pregen")
MAX_ATTEMPTS = 3
PARALLEL = 6


def _jpeg(png: bytes, quality: int = 90) -> bytes:
    out = BytesIO()
    Image.open(BytesIO(png)).convert("RGB").save(out, "JPEG", quality=quality)
    return out.getvalue()


def bible(story: Story, redo: bool) -> dict[str, bytes]:
    with db.session() as s:
        have = {c.key: c.image for c in s.scalars(select(db.Character).where(db.Character.story == story.key))}
    if redo:
        have = {}
    if "hero" not in have:
        imagegen.CALL_CONTEXT.set({"purpose": "bible", "page": None})
        have["hero"] = _jpeg(imagegen.make_character(story, "hero"))
        _save_character(story, "hero", have["hero"])
        log.info("%s: drew the hero stand-in", story.key)
    missing = [c.key for c in story.characters if c.key not in have]

    def draw(key):
        # Gemini sometimes returns no picture at all; try again before giving up.
        for attempt in range(1, MAX_ATTEMPTS + 1):
            imagegen.CALL_CONTEXT.set({"purpose": "bible", "page": None, "attempt": attempt})
            try:
                return key, _jpeg(imagegen.make_character(story, key, have["hero"]))
            except RuntimeError as exc:
                log.warning("%s: %s attempt %s failed: %s", story.key, key, attempt, exc)
                if attempt == MAX_ATTEMPTS:
                    raise

    with ThreadPoolExecutor(PARALLEL) as pool:
        for key, image in pool.map(draw, missing):
            have[key] = image
            _save_character(story, key, image)
            log.info("%s: drew %s", story.key, key)
    return have


def _save_character(story: Story, key: str, image: bytes) -> None:
    character = story.character(key)
    with db.session() as s:
        row = s.scalar(select(db.Character).where(db.Character.story == story.key, db.Character.key == key))
        if row is None:
            row = db.Character(story=story.key, key=key)
            s.add(row)
        row.name, row.description, row.image, row.created_at = character.name, character.description, image, db.now()
        s.commit()


def scene(story: Story, number: int, refs: dict[str, bytes]) -> None:
    page = story.page(number)
    best = None
    for attempt in range(1, MAX_ATTEMPTS + 1):
        imagegen.CALL_CONTEXT.set({"purpose": "scene", "page": number, "attempt": attempt})
        try:
            image = imagegen.make_scene(story, page, refs)
        except Exception as exc:
            log.warning("%s p%s attempt %s failed: %s", story.key, number, attempt, exc)
            continue
        try:
            found = imagegen.analyze(image, story, page, refs["hero"] if page.hero else None)
        except Exception as exc:
            log.warning("%s p%s attempt %s couldn't be checked: %s", story.key, number, attempt, exc)
            continue
        if best is None or found["score"] > best[1]["score"]:
            best = (image, found, attempt)
        if not found["problems"]:
            break
        log.info("%s p%s attempt %s: %s", story.key, number, attempt, found["problems"])
    if best is None:
        log.error("%s p%s: no picture after %s attempts", story.key, number, MAX_ATTEMPTS)
        return
    image, found, chosen = best
    with db.session() as s:
        row = s.scalar(select(db.Scene).where(db.Scene.story == story.key, db.Scene.number == number))
        if row is None:
            row = db.Scene(story=story.key, number=number)
            s.add(row)
        row.image, row.analysis, row.attempts, row.score = _jpeg(image), found, attempt, found["score"]
        row.created_at = db.now()
        s.commit()
    log.info("%s p%s saved (attempt %s of %s, problems: %s)", story.key, number, chosen, attempt,
             found["problems"] or "none")


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--story", choices=[*STORIES, "all"], default="all")
    parser.add_argument("--redo", default="", help="page numbers to redraw, e.g. 4,11")
    parser.add_argument("--redo-bible", action="store_true")
    parser.add_argument("--only", default="", help="draw only these pages, e.g. 1,4 (for a cheap test)")
    args = parser.parse_args()
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(message)s")
    db.init()
    imagegen.CALL_LOG = db.record_call

    redo = {int(n) for n in args.redo.split(",") if n.strip()}
    started = time.perf_counter()
    for story in (STORIES.values() if args.story == "all" else [STORIES[args.story]]):
        refs = bible(story, args.redo_bible)
        with db.session() as s:
            done = set(s.scalars(select(db.Scene.number).where(db.Scene.story == story.key)))
        only = {int(n) for n in args.only.split(",") if n.strip()}
        todo = [p.number for p in story.pages if (p.number in redo or p.number not in done) and (not only or p.number in only)]
        log.info("%s: drawing %d scenes", story.key, len(todo))
        with ThreadPoolExecutor(PARALLEL) as pool:
            list(pool.map(lambda n: scene(story, n, refs), todo))
    log.info("done in %.0fs", time.perf_counter() - started)


if __name__ == "__main__":
    main()
