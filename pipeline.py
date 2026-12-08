"""
Building a book, in the background, in named stages:

    hero     Draw the child from the photo as the story's hero.
    pages    For all 20 pages at once: put the child into the pre-drawn
             scene, check the picture, redraw it if it fails (up to 3
             generations in total, the problems fed back each time), keep
             the best, and place the words where they're clear.
    binding  Build the PDF once and store it with the book.
    done

Every step is saved as it happens (stage, per-page status, attempt number,
thumbnail), which is what the progress page shows. Pages without the hero
in them use the pre-drawn scene as it is: no call needed.
"""

import asyncio
import json
import logging
import os
import threading
import time
from io import BytesIO

from PIL import Image
from sqlalchemy import func, select

import book
import db
import imagegen
import layout
import template
import wallet
from stories import STORIES, Story

log = logging.getLogger("beanstalk.pipeline")

MAX_GENERATIONS = 3
# No new try starts on a page after this many seconds if it already has a
# picture. A try (draw + check) takes 13-20s, so a page ends by ~40s at the
# latest and the book stays under a minute (hero ~16s + pages + binding ~1s).
# At 28s, Dec 1's book started second tries at 27s and its pages took 47s.
PAGE_BUDGET = float(os.environ.get("PAGE_BUDGET_SECONDS", "22"))
# Image calls in flight at once, across all books. All 20 pages of one book
# run in parallel by default; lower it if Gemini starts rate limiting.
PARALLEL = int(os.environ.get("MAX_PARALLEL_IMAGES", "20"))
_slots = asyncio.Semaphore(PARALLEL)
STAGGER = float(os.environ.get("STAGGER_SECONDS", "0.15"))
JPEG_QUALITY = 88
THUMB_WIDTH = 360

STAGES = ("hero", "pages", "binding", "done")

# The most one book may spend on Gemini, redraws included. A book's floor
# (hero + one draw and one check per hero page) is reserved up front; a
# retry, a second hero or a redraw happens only if it still fits, otherwise
# the page keeps its best picture. $0.90 is the generation cost in writeup.md.
BOOK_BUDGET = float(os.environ.get("BOOK_BUDGET_USD", "0.90"))
# Per call, the highest seen on Dec 1 (api_calls), rounded up.
COST = {"hero": imagegen.IMAGE_COST, "describe": 0.0015, "page": imagegen.IMAGE_COST, "analysis": 0.0015}
PAGE_TRY = COST["page"] + COST["analysis"]


class Budget:
    def __init__(self, reserved: float, first_try_reserved: bool):
        self.spent = reserved  # Reserved or already spent, in dollars.
        self.first_try_reserved = first_try_reserved
        self._lock = threading.Lock()

    @classmethod
    def for_build(cls, story: Story) -> "Budget":
        hero_pages = sum(1 for n in range(1, 21) if story.page(n).hero is not None)
        return cls(COST["hero"] + COST["describe"] + hero_pages * PAGE_TRY, True)

    @classmethod
    def for_redraw(cls, book_id: str) -> "Budget":
        with db.session() as s:
            spent = s.scalar(select(func.coalesce(func.sum(db.ApiCall.cost_usd), 0))
                             .where(db.ApiCall.book_id == book_id)) or 0
        return cls(float(spent), False)

    def allow(self, cost: float) -> bool:
        with self._lock:
            if self.spent + cost > BOOK_BUDGET + 1e-9:
                return False
            self.spent += cost
            return True

# Pre-drawn scenes, loaded from the database once per story.
_scenes: dict[str, dict[int, tuple[bytes, dict]]] = {}


def jpeg(data: bytes, quality: int = JPEG_QUALITY) -> bytes:
    out = BytesIO()
    Image.open(BytesIO(data)).convert("RGB").save(out, "JPEG", quality=quality)
    return out.getvalue()


def thumb(data: bytes) -> bytes:
    image = Image.open(BytesIO(data)).convert("RGB")
    image.thumbnail((THUMB_WIDTH, THUMB_WIDTH))
    out = BytesIO()
    image.save(out, "JPEG", quality=72)
    return out.getvalue()


def scenes(story: str) -> dict[int, tuple[bytes, dict]]:
    if story not in _scenes:
        with db.session() as s:
            rows = s.scalars(select(db.Scene).where(db.Scene.story == story)).all()
            loaded = {r.number: (r.image, r.analysis or {}) for r in rows}
        if len(loaded) < 20:
            return loaded  # Don't cache a half-drawn set.
        _scenes[story] = loaded
    return _scenes[story]


def forget_scenes() -> None:
    _scenes.clear()


# ---------- Saving progress ----------


def _book(book_id: str, **fields) -> None:
    with db.session() as s:
        row = s.get(db.Book, book_id)
        for key, value in fields.items():
            setattr(row, key, value)
        s.commit()


def _page(book_id: str, number: int, **fields) -> None:
    with db.session() as s:
        page = s.scalar(select(db.PageArt).where(db.PageArt.book_id == book_id, db.PageArt.number == number))
        for key, value in fields.items():
            setattr(page, key, value)
        s.commit()


def _keep_page(book_id: str, number: int, message: str) -> None:
    with db.session() as s:
        page = s.scalar(select(db.PageArt).where(db.PageArt.book_id == book_id, db.PageArt.number == number))
        page.status, page.error = ("done" if page.data else "error"), message
        s.commit()


async def _db(fn, *args, **kwargs):
    return await asyncio.to_thread(fn, *args, **kwargs)


# ---------- One page ----------


class Job:
    """What every page of one book is drawn from, loaded once."""

    def __init__(self, row: db.Book, budget: Budget):
        self.budget = budget
        self.book_id = row.id
        self.user_id = row.user_id
        self.story: Story = STORIES[row.story]
        self.name = row.about["name"]
        self.pronoun = row.pronoun or "they"
        self.photo = row.photo
        self.hero = row.reference_data
        # The hero's looks in words (imagegen.describe_child), kept on the book.
        try:
            self.looks = json.loads(row.outfit) if row.outfit else None
        except ValueError:
            self.looks = None


def _label(job: Job, number: int, purpose: str, attempt: int = 1) -> None:
    imagegen.CALL_CONTEXT.set({"book_id": job.book_id, "user_id": job.user_id, "page": number,
                               "purpose": purpose, "attempt": attempt})


BAND = "flat empty band"
BAND_SLACK = 2.0


def _inherited_band(found: dict, scene_found: dict) -> None:
    """Some approved scenes score as banded because of a strong straight edge
    (a door lintel, a table in a dark room); they were checked by eye when
    loaded. A page drawn from one inherits the edge, so it doesn't fail for
    it unless it scores clearly worse than the scene did."""
    scene_seam = scene_found.get("seam", 0)
    if scene_seam <= imagegen.SEAM_LIMIT or found.get("seam", 0) > scene_seam + BAND_SLACK:
        return
    kept = [p for p in found.get("problems", []) if BAND not in p]
    if len(kept) < len(found.get("problems", [])):
        found["problems"] = kept
        found["score"] = found.get("score", 0) + 4


async def draw_page(job: Job, number: int, delay: float = 0, instruction: str | None = None) -> None:
    """Draw, check, and if needed redraw one page; then lay out its words
    and save it. With an instruction, it's an edit of the current picture
    (one generation: a redraw would throw away what was asked for)."""
    await asyncio.sleep(delay)
    page = job.story.page(number)
    slot = template.slot(number)
    words = job.story.words(number, job.name, job.pronoun)
    scene_image, scene_found = scenes(job.story.key)[number]
    started = time.perf_counter()

    if page.hero is None:
        # No hero on this page: the pre-drawn scene is the page.
        image, found, attempts, chosen = scene_image, scene_found, 0, 0
    else:
        current = None
        if instruction:
            with db.session() as s:
                current = s.scalar(select(db.PageArt.data).where(
                    db.PageArt.book_id == job.book_id, db.PageArt.number == number))
        best, problems, attempts = None, None, 0
        limit = 1 if instruction else MAX_GENERATIONS
        # A picture drawn (and paid for) before a restart, saved but not yet
        # checked: check that instead of drawing again (see recover).
        saved = None
        if not instruction:
            with db.session() as s:
                row = s.scalar(select(db.PageArt).where(
                    db.PageArt.book_id == job.book_id, db.PageArt.number == number))
                if row.status == "saved" and row.data:
                    saved = row.data
        for attempt in range(1, limit + 1):
            if best is not None and time.perf_counter() - started > PAGE_BUDGET:
                log.info("book=%s p%s out of time after %s tries; keeping the best", job.book_id, number, attempts)
                break
            reserved = attempt == 1 and (job.budget.first_try_reserved or saved is not None)
            if not reserved and not job.budget.allow(PAGE_TRY):
                log.info("book=%s p%s budget of $%.2f reached after %s tries", job.book_id, number,
                         BOOK_BUDGET, attempts)
                if best is None:  # A redraw with no budget left: keep the page as it was.
                    await _db(_keep_page, job.book_id, number,
                              "This book has used its drawing budget, so this page can't be redrawn.")
                    return
                break
            attempts = attempt
            fields = {"started_at": db.now()} if attempt == 1 else {}
            await _db(_page, job.book_id, number, status="drawing", attempts=attempt, error="", **fields)
            if attempt == 1 and saved is not None:
                data = saved
                log.info("book=%s p%s reusing the picture saved before the restart", job.book_id, number)
            else:
                try:
                    async with _slots:
                        if instruction:
                            _label(job, number, "edit", attempt)
                            data = await asyncio.to_thread(imagegen.edit_page, current, job.hero, job.photo,
                                                           slot.aspect, instruction)
                        else:
                            _label(job, number, "page", attempt)
                            data = await asyncio.to_thread(imagegen.place_hero, scene_image, job.hero, job.photo,
                                                           job.story, page, problems, job.looks)
                except Exception as exc:
                    log.warning("book=%s p%s attempt %s draw failed: %s", job.book_id, number, attempt, exc)
                    problems = []  # The error is logged above; it means nothing to the picture model.
                    continue
                data = jpeg(data)
                # Saved the moment it's paid for, so a restart doesn't lose it.
                # An edit isn't: until it's checked, the page keeps its picture.
                if not instruction:
                    await _db(_page, job.book_id, number, data=data)
            await _db(_page, job.book_id, number, status="checking")
            _label(job, number, "analysis", attempt)
            try:
                found = await asyncio.to_thread(imagegen.analyze, data, job.story, page, job.hero)
            except Exception as exc:
                log.warning("book=%s p%s analysis failed: %s", job.book_id, number, exc)
                found = {"faces": [], "focus": [], "hero": [], "problems": ["couldn't be checked"],
                         "score": -50, "likeness": 0}
            _inherited_band(found, scene_found)
            if best is None or found["score"] > best[1]["score"]:
                best = (data, found, attempt)
            if not found["problems"]:
                break
            problems = found["problems"]
            log.info("book=%s p%s attempt %s: %s", job.book_id, number, attempt, problems)
        if best is None:
            await _db(_page, job.book_id, number, status="error", attempts=attempts, finished_at=db.now(),
                      error=f"This page didn't draw after {attempts} tries. Press Redraw to try again.")
            db.record("page_error", user_id=job.user_id, book_id=job.book_id, detail=f"page {number}")
            return
        image, found, chosen = best

    plan = layout.place(slot, words, Image.open(BytesIO(image)), layout.protected_boxes(slot, found))
    stored = jpeg(image) if image[:3] != b"\xff\xd8\xff" else image
    await _db(
        _page, job.book_id, number,
        status="done", mime="image/jpeg", data=stored, thumb=thumb(stored), layout=plan,
        attempts=attempts, chosen_attempt=chosen, score=found.get("score"),
        analysis={k: found.get(k) for k in ("faces", "focus", "hero", "likeness", "count", "problems")},
        warnings=found.get("problems", []), error="", finished_at=db.now(),
    )
    log.info("book=%s p%s done in %.1fs (attempt %s of %s, problems: %s)", job.book_id, number,
             time.perf_counter() - started, chosen, attempts, found.get("problems") or "none")


# ---------- The whole book ----------


async def build(book_id: str) -> None:
    started = time.perf_counter()
    with db.session() as s:
        row = s.get(db.Book, book_id)
        story, user_id, photo = STORIES[row.story], row.user_id, row.photo

    if len(scenes(story.key)) < 20:
        await _db(_fail, book_id, "This story's scenes aren't ready yet. Please try again later.")
        wallet.refund_book(user_id, book_id, "scenes not ready")
        return

    budget = Budget.for_build(story)
    imagegen.SPEND_GATE.set(budget.allow)  # Copied into every page task below.
    await _db(_book, book_id, stage="hero", reference_status="drawing")
    imagegen.CALL_CONTEXT.set({"book_id": book_id, "user_id": user_id, "purpose": "reference", "page": None})
    try:
        hero = jpeg(await asyncio.to_thread(imagegen.make_hero, photo, story,
                                            lambda: budget.allow(COST["hero"])))
    except Exception as exc:
        log.warning("book=%s hero failed: %s", book_id, exc)
        await _db(_fail, book_id, _customer_message(exc))
        wallet.refund_book(user_id, book_id, "the hero couldn't be drawn")
        db.record("book_failed", user_id=user_id, book_id=book_id, detail=str(exc))
        return
    try:
        looks = await asyncio.to_thread(imagegen.describe_child, hero)
    except Exception as exc:  # Pages still draw without it, just less reliably.
        log.warning("book=%s couldn't describe the hero: %s", book_id, exc)
        looks = {}
    await _db(_book, book_id, reference_mime="image/jpeg", reference_data=hero, outfit=json.dumps(looks),
              reference_status="done", stage="pages")
    log.info("book=%s hero drawn in %.1fs", book_id, time.perf_counter() - started)

    with db.session() as s:
        job = Job(s.get(db.Book, book_id), budget)
    await asyncio.gather(*(draw_page(job, n, delay=i * STAGGER) for i, n in enumerate(range(1, 21))))
    await bind(book_id)
    seconds = time.perf_counter() - started
    log.info("book=%s finished in %.1fs (at most $%.3f of $%.2f)", book_id, seconds, budget.spent, BOOK_BUDGET)
    db.record("book_ready", user_id=user_id, book_id=book_id, detail=f"{seconds:.0f}s")


async def redraw(book_id: str, numbers: int | list[int], instruction: str | None = None) -> None:
    """Redraw (or edit) one or more pages of a finished book, all at once,
    then rebind the PDF. Spending comes out of the book's same $0.90."""
    numbers = [numbers] if isinstance(numbers, int) else sorted(set(numbers))
    budget = await _db(Budget.for_redraw, book_id)
    imagegen.SPEND_GATE.set(budget.allow)
    with db.session() as s:
        job = Job(s.get(db.Book, book_id), budget)
    await asyncio.gather(*(draw_page(job, n, delay=i * STAGGER, instruction=instruction)
                           for i, n in enumerate(numbers)))
    await bind(book_id)


async def resume(book_id: str, numbers: list[int]) -> None:
    """Finish a book a restart interrupted: draw the pages that weren't
    saved, from what's left of its budget, then bind. Runs on the server,
    so it doesn't matter whether the person still has the page open."""
    log.info("book=%s resuming pages %s after a restart", book_id, numbers)
    with db.session() as s:
        user_id = s.get(db.Book, book_id).user_id
    # Counted before drawing: if this crashes the server again, it counts.
    db.record("book_resumed", user_id=user_id, book_id=book_id, detail=f"pages {numbers}")
    await redraw(book_id, numbers)


async def bind(book_id: str) -> None:
    await _db(_book, book_id, stage="binding")
    started = time.perf_counter()
    with db.session() as s:
        row = s.get(db.Book, book_id)
        pages = sorted(row.pages, key=lambda p: p.number)
        complete = len(pages) == 20 and all(p.data for p in pages)
        if complete:
            args = (STORIES[row.story], [(p.data, p.layout) for p in pages], row.about, row.reference_data, row.created_at)
    pdf = await asyncio.to_thread(book.build_pdf, *args) if complete else None
    await _db(_book, book_id, pdf=pdf, stage="done", status="ready", finished_at=db.now())
    if pdf:
        log.info("book=%s PDF bound in %.1fs, %.1f MB", book_id, time.perf_counter() - started, len(pdf) / 1e6)


def _customer_message(exc: Exception) -> str:
    """What the customer reads when the hero can't be drawn. The raw error goes to the log only."""
    text = str(exc)
    if any(k in text for k in ("RESOURCE_EXHAUSTED", "402", "429", "503", "UNAVAILABLE", "quota")):
        return ("Our picture service is busy or unavailable right now, so we couldn't make your book. "
                "Your $0.99 has been returned to your wallet. Please try again later.")
    return ("We couldn't draw your child from this photo. Your $0.99 has been returned to your wallet. "
            "Please try a clear, well-lit photo of one child facing the camera.")


def _fail(book_id: str, message: str) -> None:
    with db.session() as s:
        row = s.get(db.Book, book_id)
        row.status, row.error, row.reference_status, row.stage = "failed", message, "error", "done"
        for page in row.pages:
            if page.status != "done":
                page.status = "error"
        s.commit()


MAX_RESUMES = 2


def recover() -> dict[str, list[int]]:
    """A restart kills any book mid-build. Returns {book_id: pages} to draw
    again on the server (see resume). A book with no hero yet is failed and
    refunded; one that has already been resumed MAX_RESUMES times (so it may
    be what keeps crashing the server) is left for the person to redraw."""
    message = "The server restarted while this was being drawn. Press Redraw to try again."
    to_resume: dict[str, list[int]] = {}
    with db.session() as s:
        stuck = s.scalars(select(db.Book).where(db.Book.status == "generating")).all()
        for row in stuck:
            unfinished = [p for p in row.pages if p.status != "done"]
            resumes = s.scalar(select(func.count()).select_from(db.Event).where(
                db.Event.book_id == row.id, db.Event.kind == "book_resumed")) or 0
            if not row.reference_data:
                row.status, row.error, row.reference_status, row.stage = "failed", message, "error", "done"
            elif resumes < MAX_RESUMES:  # With no pages left, it only needs binding.
                row.stage, row.pdf = "pages", None
                to_resume[row.id] = sorted(p.number for p in unfinished)
                for page in unfinished:  # "saved": drawn and paid for, only the check is left.
                    page.status, page.error = ("saved" if page.data else "pending"), ""
                continue
            else:
                row.status, row.stage = "ready", "done"
            for page in unfinished:
                page.status = "done" if page.data else "error"
                page.error = "" if page.data else message
        s.commit()
    for row in stuck:
        if row.status == "failed":
            wallet.refund_book(row.user_id, row.id, "interrupted by a server restart")
    if stuck:
        log.warning("Recovered %d books interrupted by a restart; resuming %d", len(stuck), len(to_resume))
    return to_resume
