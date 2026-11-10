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
    "gemini-3.8-flash": (0.50, 3.00, 0.0),
}
DEFAULT_RATE = (0.50, 3.00, 60.0)

# The price of one book, in cents.
BOOK_PRICE_CENTS = int(os.environ.get("BOOK_PRICE_CENTS", "99"))


def rate(model: str) -> tuple[float, float, float]:
    return RATES.get(model, DEFAULT_RATE)


def cost(model: str, input_tokens: int, output_tokens: int, images: int) -> float:
    """Dollars for one call. Output tokens of a call that returned images
    are billed at the image rate."""
    rin, rtext, rimage = rate(model)
    out_rate = rimage if images else rtext
    return (input_tokens * rin + output_tokens * out_rate) / 1_000_000
