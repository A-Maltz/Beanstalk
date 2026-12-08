"""
Checks what the person typed before anything is drawn or printed.

The name must look like a real first name (letters, at most a few words, not
an insult, a slur or a joke), and the About Me details must be fit for a
children's book. Two layers:

1. Local rules, free and instant: allowed characters, length, and a list of
   words that are never OK (matched after undoing l33t-speak and spacing
   tricks like "b.u.t.t").
2. A short model check (text only, a fraction of a cent) for what a list
   can't catch: "Stinky Poopface", a celebrity's insult, a threat in the
   About Me. If the model can't be reached, the local rules still apply, and
   the failure is logged.
"""

import json
import logging
import re
import unicodedata

from google.genai import types

import imagegen

log = logging.getLogger("checks")

# Whole words never allowed in a name or on a page. Kept short and blunt on
# purpose; the model check handles everything subtler.
BLOCKED = {
    "fuck", "fucker", "fucking", "shit", "shitty", "bitch", "bastard", "cunt", "dick", "dickhead", "cock",
    "pussy", "asshole", "arse", "arsehole", "slut", "whore", "wanker", "twat", "prick", "piss", "crap",
    "damn", "nigger", "nigga", "faggot", "fag", "retard", "retarded", "spastic", "tranny", "kike", "spic",
    "chink", "gook", "wetback", "dyke", "nazi", "hitler", "rape", "rapist", "porn", "sex", "sexy", "nude",
    "penis", "vagina", "boob", "boobs", "tits", "suicide", "cocaine",
}
# Fine in a sentence ("scared of dead leaves") but never as a name.
NOT_A_NAME = BLOCKED | {
    "poop", "poo", "poopy", "fart", "butt", "idiot", "stupid", "dumb", "moron", "loser", "ugly", "fat", "fatty",
    "kill", "killer", "die", "dead", "murder", "weed", "stinky", "smelly", "booger", "dummy", "jerk", "nobody",
    "mom", "dad", "kid", "child", "baby", "test", "asdf", "lol", "your", "yourmom",
}
LEET = str.maketrans({"0": "o", "1": "i", "3": "e", "4": "a", "5": "s", "7": "t", "@": "a", "$": "s", "!": "i"})
NAME_RE = re.compile(r"^[^\W\d_]+(?:[ '\-.][^\W\d_]+)*\.?$")


def _plain(text: str) -> str:
    """Lowercase, accents off, l33t undone."""
    text = unicodedata.normalize("NFKD", text)
    text = "".join(ch for ch in text if not unicodedata.combining(ch))
    return text.lower().translate(LEET)


def _blocked_word(text: str, words=BLOCKED) -> str | None:
    plain = _plain(text)
    for word in re.findall(r"[a-z]+", plain):
        if word in words:
            return word
    # Spaced or dotted out: "b u t t", "s.h.i.t".
    for run in re.findall(r"\b(?:[a-z][\s.\-_*]+){2,}[a-z]\b", plain):
        squashed = re.sub(r"[^a-z]", "", run)
        for word in words:
            if len(word) >= 3 and word in squashed:
                return word
    return None


def _local(about: dict) -> str | None:
    name = about.get("name", "").strip()
    if not name:
        return "Please tell us the child's name."
    if not NAME_RE.match(name):
        return "The name can only use letters, spaces, hyphens and apostrophes, like Maya or Mary-Kate."
    if len(name.split()) > 3:
        return "Please use just the child's first name (or first and last)."
    no_vowel = len(name) > 3 and not re.search(r"[aeiouyAEIOUY]|[^\x00-\x7f]", name)
    if no_vowel or re.search(r"(.)\1\1", name.lower()):
        return f"“{name}” doesn't look like a real name. Please type the child's real name."
    if _blocked_word(name, NOT_A_NAME):
        return "That name can't go in a children's book. Please type the child's real name."
    for key, label in (("age", "Age"), ("favorites", "Favorite things"), ("about", "All about me")):
        if _blocked_word(about.get(key, "")):
            return f"“{label}” has words that can't be printed in a children's book. Please change them."
    age = about.get("age", "").strip()
    if age and not re.fullmatch(r"\d{1,2}( (years?|yrs?)( old)?)?|\d{1,2} ?(and a half|1/2|½)", age.lower()):
        return "Please write the age as a number, like 6."
    return None


PROMPT = """You check what a parent typed for a personalized children's picture book before it is printed.

Name: {name!r}
Age: {age!r}
Favorite things: {favorites!r}
All about me: {about!r}

Answer in JSON:
- "name_ok": true if the name could plausibly be a real child's first name or nickname from any culture (uncommon, made-up-sounding and non-English names are fine). false if it is an insult, a slur, an epithet, a rude or bathroom joke, a sexual or violent word, a brand or celebrity used as a joke, or plainly not a name ("Dumb Kid", "Poopy McFart", "Your Mom").
- "name_reason": if false, a short reason a parent would understand.
- "details_ok": true if every other field is fine to print in a book for young children. false for profanity, insults about anyone, sexual content, violence or threats, hate, drugs, or personal data that shouldn't be printed (a home address, phone number, school name with class, or password).
- "details_reason": if false, which field and why, briefly.
Empty fields are fine: everything except the name is optional. Any age is fine, adults included: the hero can be a grown-up (a gift for a parent, a teacher, a friend), so never reject a field because of the age or because the person isn't a young child. Be fair: ordinary kid things ("loves zombies", "scared of the dark", "hates broccoli") are fine."""


def _model(about: dict) -> str | None:
    if imagegen.FAKE_IMAGES:
        return None
    try:
        response = imagegen._generate(
            imagegen.DETECT_MODEL,
            [PROMPT.format(**{k: about.get(k, "") for k in ("name", "age", "favorites", "about")})],
            types.GenerateContentConfig(response_mime_type="application/json", temperature=0),
        )
        verdict = json.loads(response.text)
    except Exception as exc:  # A checker outage shouldn't stop every book; the local rules still ran.
        log.warning("content check unavailable: %s", exc)
        return None
    if not verdict.get("name_ok", True):
        return f"That name can't go in the book: {(verdict.get('name_reason') or 'it does not look like a real name').rstrip('.')}. Please type the child's real name."
    if not verdict.get("details_ok", True):
        return f"Some details can't be printed: {(verdict.get('details_reason') or 'please reword them').rstrip('.')}."
    return None


_SEEN: dict[tuple, str | None] = {}


def check_about(about: dict) -> str | None:
    """None if everything can be printed, otherwise a message for the form.
    Verdicts are remembered, so the pre-check on the form and the check when
    the book is ordered cost one model call between them."""
    key = tuple(about.get(k, "") for k in ("name", "age", "favorites", "about"))
    if key in _SEEN:
        return _SEEN[key]
    problem = _local(about) or _model(about)
    if len(_SEEN) > 2000:
        _SEEN.clear()
    _SEEN[key] = problem
    if problem:
        log.info("about rejected: %s", problem)
    return problem
