"""
What each Gemini call costs, estimated from the token counts the API returns
with every response (usage_metadata). Rates are US dollars per million
tokens. Google bills image output as tokens too (about 1,100-1,300 tokens
for a ~1K image).

These rates are estimates: Google's pricing page is the authority and
changes. Correct them here (or with env vars) and every cost the app shows
follows, including past calls (cost is recomputed from stored tokens on the
costs page).
"""

import os

# model -> (input $/M tokens, text output $/M, image output $/M)
RATES = {
    "gemini-3.1-flash-lite-image": (0.25, 1.50, 30.0),
    "gemini-3.1-flash-image": (0.50, 3.00, 60.0),
    # Checked against Google's pricing page on Nov 16, 2026. 3.8 Flash's
    # introductory price doubles on Jan 1, 2027 (to 1.50 / 7.50).
    "gemini-3.8-flash": (0.75, 3.75, 0.0),
    "gemini-3.1-flash-lite": (0.25, 1.50, 0.0),
    "gemini-2.5-flash-lite": (0.10, 0.40, 0.0),
}
DEFAULT_RATE = (0.50, 3.00, 60.0)

# The price of one book, in cents.
BOOK_PRICE_CENTS = int(os.environ.get("BOOK_PRICE_CENTS", "99"))


def rate(model: str) -> tuple[float, float, float]:
    return RATES.get(model, DEFAULT_RATE)


# A 1K picture is 1,120 image tokens (Google's pricing page). A picture call
# also returns ~375 text/thinking tokens, billed at the text rate.
IMAGE_TOKENS = 1120


def cost(model: str, input_tokens: int, output_tokens: int, images: int, image_tokens: int | None = None) -> float:
    """Dollars for one call. Image output tokens bill at the image rate and
    the rest of the output at the text rate. Calls logged before the split
    was recorded assume 1,120 image tokens per picture."""
    rin, rtext, rimage = rate(model)
    if image_tokens is None:
        image_tokens = min(output_tokens, IMAGE_TOKENS * images)
    text_tokens = max(0, output_tokens - image_tokens)
    return (input_tokens * rin + image_tokens * rimage + text_tokens * rtext) / 1_000_000


# ---------- Printed copies ----------

# What we charge for one printed, bound copy. Shipping and tax are added on
# top at exactly what Lulu charges for the address and speed chosen.
PRINT_BOOK_CENTS = int(os.environ.get("PRINT_BOOK_CENTS", "1999"))
# Card fees on the money that funds it: Stripe's standard 2.9% + 30c.
STRIPE_PERCENT, STRIPE_FIXED_CENTS = 0.029, 30


def cents_up(dollars: float) -> int:
    """Dollars to whole cents, rounding up, so we never undercharge."""
    import math
    return math.ceil(round(dollars * 100, 4))


def print_margin(price_cents: int, lulu_total: float, generation: float) -> dict:
    """Our side of one printed order, in dollars."""
    price = price_cents / 100
    card = price * STRIPE_PERCENT + STRIPE_FIXED_CENTS / 100
    cost = lulu_total + generation + card
    return {"price": price, "lulu": lulu_total, "generation": generation, "card": card,
            "cost": cost, "margin": price - cost, "margin_pct": (price - cost) / price * 100 if price else 0}
