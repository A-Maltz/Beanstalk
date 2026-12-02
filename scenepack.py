"""
Draw pre-made scenes by hand (e.g. in Google AI Studio) instead of through
the API, then load them into the database with the same checks the app uses.

    python scenepack.py export jack:8,14 red:8,11   # writes scene-pack/
    python scenepack.py export jack:bible red:bible # the character pictures
    python scenepack.py import                      # reads scene-pack/done/

A new bible means every scene must be redrawn from it: import the bible
pictures first, then export and draw the scenes (their prompts attach the
cast pictures from the database).

export writes scene-pack/README.md (one prompt per page, with which cast
pictures to attach, in order) and the cast pictures themselves in
scene-pack/cast/. Save each finished picture as scene-pack/done/jack-08.png
(any image type). import fits each to its page shape, runs the band/seam
check and the picture check (a fraction of a cent each, text only), shows
the verdict, and saves the ones that pass. --force saves failures too.
"""

import argparse
import sys
from io import BytesIO
from pathlib import Path

from dotenv import load_dotenv

load_dotenv()

from PIL import Image
from sqlalchemy import select

import db
import imagegen
import template
from stories import STORIES

PACK = Path(__file__).with_name("scene-pack")


def _cast(story_key: str) -> dict[str, bytes]:
    with db.session() as s:
        return {c.key: c.image for c in s.scalars(select(db.Character).where(db.Character.story == story_key))}


def export(targets: list[str]) -> None:
    (PACK / "cast").mkdir(parents=True, exist_ok=True)
    (PACK / "done").mkdir(exist_ok=True)
    lines = [
        "# Scenes to draw by hand",
        "",
        "For each page below, in Google AI Studio (aistudio.google.com):",
        "",
        "1. Start a **new chat** (Create prompt) so earlier pictures don't leak in.",
        "2. Model: **Nano Banana 2 Lite** (`gemini-3.1-flash-lite-image`). Set the **aspect ratio** listed.",
        "3. Attach the files listed, **in that order**, from the `cast` folder.",
        "4. Paste the prompt and run it.",
        "5. Check it: one continuous picture, no empty band or second strip, no text, the right characters.",
        "   If it's wrong, run it again.",
        "6. Download it and save it into the `done` folder with the exact file name listed.",
        "",
        "When they're all saved, run `python scenepack.py import`.",
        "",
    ]
    captured: list[str] = []
    real_draw = imagegen._draw
    imagegen._draw = lambda prompt, *images, aspect: (captured.append(prompt), b"")[1]
    try:
        for target in targets:
            story_key, numbers = target.split(":")
            story = STORIES[story_key]
            cast = _cast(story_key)
            if numbers == "bible":
                lines += _bible_lines(story, cast, captured)
                continue
            for key, image in cast.items():
                (PACK / "cast" / f"{story_key}-{key}.jpg").write_bytes(image)
            for n in (int(x) for x in numbers.split(",")):
                page = story.page(n)
                keys = (["hero"] if page.hero else []) + list(page.cast)
                imagegen.make_scene(story, page, {k: cast[k] for k in keys if k in cast})
                attach = [f"`cast/{story_key}-{k}.jpg`" for k in keys]
                lines += [
                    f"## {story.title}, page {n}",
                    "",
                    f"- **Save as:** `done/{story_key}-{n:02d}.png`",
                    f"- **Aspect ratio:** {template.slot(n).aspect}",
                    f"- **Attach, in order:** {', '.join(attach) if attach else 'nothing'}",
                    "",
                    "```text",
                    captured[-1].strip(),
                    "```",
                    "",
                ]
    finally:
        imagegen._draw = real_draw
    (PACK / "README.md").write_text("\n".join(lines), encoding="utf-8")
    print(f"wrote {PACK / 'README.md'} and {len(list((PACK / 'cast').iterdir()))} cast pictures")


def _bible_lines(story, cast: dict[str, bytes], captured: list[str]) -> list[str]:
    """Prompts for the character pictures: the hero stand-in first, then
    everyone else matched to it (attach the NEW stand-in, saved in done/)."""
    lines = [f"## {story.title}: characters (draw the hero first)", ""]
    placeholder = cast.get("hero") or next(iter(cast.values()), None)
    for character in story.characters:
        key = character.key
        imagegen.make_character(story, key, None if key == "hero" else placeholder)
        attach = "nothing" if key == "hero" else f"`done/{story.key}-hero.png` (the one you just drew)"
        lines += [
            f"### {character.name}", "",
            f"- **Save as:** `done/{story.key}-{key}.png`",
            "- **Aspect ratio:** 3:4",
            f"- **Attach:** {attach}", "",
            "```text", captured[-1].strip(), "```", "",
        ]
    return lines


def _import_character(path: Path, story_key: str, key: str) -> None:
    story = STORIES[story_key]
    story.character(key)  # A wrong file name fails here, before anything is saved.
    out = BytesIO()
    imagegen._fit(imagegen._trim_bars(Image.open(path).convert("RGB")), "3:4").save(out, "JPEG", quality=90)
    image = out.getvalue()
    # Only the child is checked: its picture becomes the cover and About Me
    # portrait. A big animal (the hen) can touch the edge on a plain background.
    busy = imagegen.edge_busyness(image)
    if key == "hero" and busy > imagegen.EDGE_LIMIT:
        print(f"{path.name}: the background isn't plain at the edges ({busy:.0f}); draw it again")
        return
    with db.session() as s:
        row = s.scalar(select(db.Character).where(db.Character.story == story_key, db.Character.key == key))
        if row is None:
            row = db.Character(story=story_key, key=key)
            s.add(row)
        character = story.character(key)
        row.name, row.description, row.image, row.created_at = character.name, character.description, image, db.now()
        s.commit()
    print(f"{path.name}: saved as {story_key}'s {key}")


def import_done(force: bool, seam_ok: set[str] = frozenset(), only: set[str] = frozenset()) -> None:
    files = sorted(p for p in (PACK / "done").iterdir() if p.suffix.lower() in (".png", ".jpg", ".jpeg", ".webp")
                   and (not only or p.stem in only))
    if not files:
        sys.exit(f"Nothing in {PACK / 'done'}")
    imagegen.CALL_LOG = db.record_call
    # Characters first: the scene checks compare the hero with the stand-in.
    scenes_ = []
    for path in files:
        story_key, number = path.stem.split("-", 1)
        if number.isdigit():
            scenes_.append(path)
        else:
            _import_character(path, story_key, number)
    for path in scenes_:
        story_key, number = path.stem.split("-")
        story, n = STORIES[story_key], int(number)
        page, slot = story.page(n), template.slot(n)
        raw = Image.open(path).convert("RGB")
        if imagegen._off_shape(raw, slot.aspect) >= imagegen.FIT_TOLERANCE:
            print(f"{path.name}: wrong shape ({raw.width}x{raw.height}, page needs {slot.aspect}); draw it again")
            continue
        out = BytesIO()
        imagegen._fit(imagegen._trim_bars(raw), slot.aspect).save(out, "JPEG", quality=90)
        image = out.getvalue()
        imagegen.CALL_CONTEXT.set({"purpose": "scene", "page": n, "attempt": 1})
        try:
            found = imagegen.analyze(image, story, page, _cast(story_key).get("hero") if page.hero else None)
        except Exception as exc:  # A garbled reply: skip it, the rest still load.
            print(f"{path.name}: couldn't be checked ({exc}); run it again with --only {path.stem}")
            continue
        if path.stem in seam_ok:
            # Checked by eye: a strong straight edge (a door lintel, a table)
            # in a dark room can score like a band without being one.
            found["problems"] = [p for p in found["problems"] if "flat empty band" not in p]
        verdict = "PASS" if not found["problems"] else "FAIL: " + "; ".join(found["problems"])
        print(f"{path.name}: seam {found.get('seam')} - {verdict}")
        if found["problems"] and not force:
            continue
        with db.session() as s:
            row = s.scalar(select(db.Scene).where(db.Scene.story == story_key, db.Scene.number == n))
            if row is None:
                row = db.Scene(story=story_key, number=n)
                s.add(row)
            row.image, row.analysis, row.attempts, row.score = image, found, 1, found["score"]
            row.created_at = db.now()
            s.commit()
        print(f"  saved {story_key} page {n}")


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("action", choices=["export", "import"])
    parser.add_argument("targets", nargs="*", help="story:pages, e.g. jack:8,14 red:11")
    parser.add_argument("--force", action="store_true", help="save pictures that fail the check too")
    parser.add_argument("--seam-ok", default="", help="files checked by eye for bands, e.g. jack-02,jack-12")
    parser.add_argument("--only", default="", help="import just these files, e.g. jack-04,red-09")
    args = parser.parse_args()
    db.init()
    names = lambda text: set(filter(None, text.split(",")))
    if args.action == "export":
        export(args.targets)
    else:
        import_done(args.force, names(args.seam_ok), names(args.only))
