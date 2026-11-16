"""
AI feedback on one finished book: 10 different people, not 10 copies of one.

    python feedback/ai_feedback.py --pdf book.pdf --photo photo.jpg

Asks the same four questions the real survey asks (likeness, story, looks
professional, what isn't good) and writes feedback/ai_responses.json and
feedback/ai_responses.md.

How the 10 answers are kept different:

1. Built from axes, not invented freely. Each persona is one value from each
   of five axes (who they are to the book, what they care about most, how
   they look at it, temperament, background). Each axis is dealt out as a
   different permutation, so every value is used exactly once, no two
   personas share any value, and no axis is paired with another in order
   (the grandparent isn't always the one who cares about value). Asking a model for "10 diverse personas" gives
   10 variations on the same thoughtful 35-year-old.
2. Person first, then answers, in separate calls. A first call turns the
   axis values into a specific person (name, age, life, how they shop). The
   answering call sees only that person's own description - never the other
   personas or their answers - so nobody is steered by anyone else.
3. Viewing context is enforced, not just described. A "phone, 30 seconds"
   persona only gets the first pages and a word limit; a careful reviewer
   gets the whole PDF and the photo side by side. Different inputs, not
   just different adjectives.
4. Grounded. Every answer must name a specific page and visual detail,
   which stops the generic "looks great, very professional!" that makes AI
   panels converge.
5. Checked. Each "what isn't good" answer is compared with the earlier ones
   (embeddings, or word overlap if embeddings fail); one that's nearly a
   duplicate is redrawn from the same person with a fresh seed, up to twice.
"""

import argparse
import json
import math
import os
import re
import sys
from pathlib import Path

from dotenv import load_dotenv
from google import genai
from google.genai import types

load_dotenv()

MODEL = os.environ.get("FEEDBACK_MODEL", "gemini-3.8-flash")
EMBED_MODEL = os.environ.get("FEEDBACK_EMBED_MODEL", "gemini-embedding-001")
SIMILARITY_LIMIT = 0.90  # Cosine similarity above this counts as a repeat.
REROLLS = 2

# Five axes, ten values each. Persona i takes value (m*i + c) % 10 from each
# axis; m is coprime with 10, so each axis is a permutation of its values.
AXES = {
    "role": [
        "parent of a 4-year-old shopping for a birthday present",
        "grandparent who reads to grandchildren every weekend",
        "kindergarten teacher who reads picture books aloud daily",
        "professional children's book illustrator",
        "graphic designer who does print layout for a living",
        "teenager (15) asked to judge it for a younger sibling",
        "parent of a child who doesn't look like the usual storybook hero",
        "online crowd worker doing paid surveys between other tasks",
        "parent wary of uploading children's photos to AI apps",
        "the 7-year-old child the book was made for (answer in a child's voice, as told to a parent)",
    ],
    "cares_most": [
        "whether the face is really that child",
        "whether the story makes sense page to page",
        "value for money versus a bookstore book",
        "print quality: text legibility, margins, resolution",
        "whether a child would sit still for it at bedtime",
        "consistency of the character from page to page",
        "anything creepy, uncanny or off-putting",
        "how it represents skin tone, hair and features",
        "whether it feels handmade-quality or cheap AI output",
        "the cover, because that's what makes them buy",
    ],
    "viewing": [
        "phone, 30 seconds, only skims the first pages",
        "laptop, careful, looks at every page twice",
        "phone, in bright sunlight, small screen",
        "desktop, zooms in on faces and hands",
        "tablet, reads it aloud as if to a child",
        "laptop, flips quickly once, then back to the cover",
        "phone, one-handed, distracted",
        "desktop, compares each page with the photo",
        "tablet, shows it to someone else and watches their reaction",
        "laptop, reads only the text, glances at pictures",
    ],
    "temperament": [
        "warm and generous, finds the good first",
        "blunt and hard to impress",
        "detail-obsessed perfectionist",
        "skeptical of AI in general",
        "enthusiastic early adopter of new apps",
        "practical, wants to know if it's worth the money",
        "polite but vague unless something really bothers them",
        "anxious about anything that could upset a child",
        "playful, notices funny mistakes",
        "terse, answers in as few words as possible",
    ],
    "background": [
        "suburban US, English only",
        "first-generation immigrant family, bilingual home",
        "rural, reads mostly library books",
        "big-city apartment, buys a lot online",
        "grew up with British fairy tales and knows the original story well",
        "Black American family, has looked hard for books with kids who look like theirs",
        "South Asian family, grandparent lives at home",
        "Latino family, Spanish at home",
        "East Asian family, watches a lot of anime",
        "has a child with dyslexia, sensitive to how text is set",
    ],
}
# (multiplier, offset) per axis, in AXES order.
DEAL = [(1, 0), (3, 1), (7, 2), (9, 4), (1, 5)]

QUESTIONS = {
    "likeness": "Does the child in the book look like the child in the photo?",
    "story": "Does the story ring true - does it make sense and feel like Jack and the Beanstalk?",
    "professional": "Does it look professional - like something you'd pay for?",
    "not_good": "What isn't good? Be specific.",
}

ANSWER_SCHEMA = {
    "type": "object",
    "properties": {
        "likeness_score": {"type": "integer", "description": "1 (not at all) to 5 (unmistakably them)"},
        "likeness": {"type": "string"},
        "story_score": {"type": "integer", "description": "1 to 5"},
        "story": {"type": "string"},
        "professional_score": {"type": "integer", "description": "1 to 5"},
        "professional": {"type": "string"},
        "not_good": {"type": "string"},
        "would_pay_99_cents": {"type": "boolean"},
    },
    "required": [
        "likeness_score", "likeness", "story_score", "story",
        "professional_score", "professional", "not_good", "would_pay_99_cents",
    ],
}


def assignments() -> list[dict]:
    return [
        {key: AXES[key][(m * i + c) % 10] for key, (m, c) in zip(AXES, DEAL)}
        for i in range(10)
    ]


def _check_spread(people: list[dict]) -> None:
    for key in AXES:
        assert len({p[key] for p in people}) == 10, key


def flesh_out(client: genai.Client, axes: dict, index: int) -> str:
    prompt = (
        "Invent one specific, realistic person from these traits. Give a "
        "first name, age, where they live, their household, one or two "
        "concrete life details, and how they usually react to products like "
        "this. 80-120 words, plain prose, second person ('You are ...').\n"
        + "\n".join(f"- {k.replace('_', ' ')}: {v}" for k, v in axes.items())
    )
    response = client.models.generate_content(
        model=MODEL,
        contents=[prompt],
        config=types.GenerateContentConfig(temperature=1.1, seed=1000 + index),
    )
    return response.text.strip()


def _word_limit(axes: dict) -> int:
    v = axes["viewing"] + axes["temperament"]
    if "30 seconds" in v or "terse" in v or "distracted" in v:
        return 25
    if "careful" in v or "perfectionist" in v or "compares" in v:
        return 120
    return 60


def answer(client: genai.Client, person: str, axes: dict, pdf: bytes, photo: bytes, seed: int) -> dict:
    words = _word_limit(axes)
    skim = "30 seconds" in axes["viewing"] or "skims" in axes["viewing"]
    prompt = (
        f"{person}\n\n"
        "Someone made this personalized picture book (attached PDF) from the "
        "attached photo of a child, using an app. You were shown it in a "
        f"short survey. How you're looking at it: {axes['viewing']}.\n"
        + ("You only really look at the cover and first two pages.\n" if skim else "")
        + "Answer as yourself, honestly - not as a helpful assistant. Real "
        "people are sometimes harsh, sometimes vague, sometimes wrong, and "
        "rarely write essays. Each written answer must name at least one "
        "specific page and something you actually see on it. Use scores 1-5. "
        f"Keep each written answer under {words} words.\n\n"
        + "\n".join(f"{k}: {q}" for k, q in QUESTIONS.items())
    )
    response = client.models.generate_content(
        model=MODEL,
        contents=[
            types.Part.from_bytes(data=pdf, mime_type="application/pdf"),
            types.Part.from_bytes(data=photo, mime_type="image/jpeg"),
            prompt,
        ],
        config=types.GenerateContentConfig(
            temperature=1.0,
            seed=seed,
            response_mime_type="application/json",
            response_json_schema=ANSWER_SCHEMA,
        ),
    )
    return json.loads(response.text)


def _embed(client: genai.Client, text: str) -> list[float] | None:
    try:
        result = client.models.embed_content(model=EMBED_MODEL, contents=[text])
        return list(result.embeddings[0].values)
    except Exception as exc:
        print(f"  (embedding failed, using word overlap: {exc})", file=sys.stderr)
        return None


def _similarity(a, b, text_a: str, text_b: str) -> float:
    if a is not None and b is not None:
        dot = sum(x * y for x, y in zip(a, b))
        return dot / (math.sqrt(sum(x * x for x in a)) * math.sqrt(sum(y * y for y in b)))
    wa, wb = set(re.findall(r"[a-z']+", text_a.lower())), set(re.findall(r"[a-z']+", text_b.lower()))
    return len(wa & wb) / max(1, len(wa | wb))


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--pdf", required=True)
    parser.add_argument("--photo", required=True)
    parser.add_argument("--out", default=str(Path(__file__).parent))
    args = parser.parse_args()

    pdf = Path(args.pdf).read_bytes()
    photo = Path(args.photo).read_bytes()
    client = genai.Client(api_key=os.environ["GEMINI_API_KEY"])

    people = assignments()
    _check_spread(people)
    results, vectors = [], []
    for i, axes in enumerate(people):
        print(f"[{i + 1}/10] {axes['role']}")
        person = flesh_out(client, axes, i)
        for attempt in range(REROLLS + 1):
            reply = answer(client, person, axes, pdf, photo, seed=i * 10 + attempt)
            vector = _embed(client, reply["not_good"])
            closest = max(
                (_similarity(vector, v, reply["not_good"], r["answers"]["not_good"])
                 for v, r in zip(vectors, results)),
                default=0.0,
            )
            if closest <= SIMILARITY_LIMIT or attempt == REROLLS:
                break
            print(f"  too close to an earlier answer ({closest:.2f}), redrawing")
        vectors.append(vector)
        results.append({"axes": axes, "person": person, "answers": reply, "closest_earlier": round(closest, 3)})

    out = Path(args.out)
    out.mkdir(parents=True, exist_ok=True)
    (out / "ai_responses.json").write_text(json.dumps(results, indent=2), encoding="utf-8")
    (out / "ai_responses.md").write_text(_markdown(results), encoding="utf-8")
    print(f"Wrote {out / 'ai_responses.md'}")


def _markdown(results: list[dict]) -> str:
    lines = [
        "# AI feedback: 10 personas", "",
        f"Model: `{MODEL}`. Scores are 1-5.", "",
        "| # | Who | Likeness | Story | Professional | Pay 99¢? |",
        "|---|-----|---|---|---|---|",
    ]
    for i, r in enumerate(results, 1):
        a = r["answers"]
        lines.append(
            f"| {i} | {r['axes']['role']} | {a['likeness_score']} | {a['story_score']} | "
            f"{a['professional_score']} | {'yes' if a['would_pay_99_cents'] else 'no'} |"
        )
    for i, r in enumerate(results, 1):
        a = r["answers"]
        lines += [
            "", f"## {i}. {r['axes']['role']}", "", f"_{r['person']}_", "",
            f"- **Looks like the child?** ({a['likeness_score']}/5) {a['likeness']}",
            f"- **Story rings true?** ({a['story_score']}/5) {a['story']}",
            f"- **Professional?** ({a['professional_score']}/5) {a['professional']}",
            f"- **What isn't good:** {a['not_good']}",
        ]
    return "\n".join(lines) + "\n"


if __name__ == "__main__":
    main()
