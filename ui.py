"""Shared page bits: the template engine and the signed-in account summary
shown in the header of every page."""

from pathlib import Path

from fastapi import Request
from fastapi.templating import Jinja2Templates

import db
import imagegen

templates = Jinja2Templates(directory="templates")
# Appended to the stylesheet URL so browsers fetch the new CSS after a deploy
# instead of reusing a cached copy.
templates.env.globals["static_version"] = int(Path("static/style.css").stat().st_mtime)
templates.env.globals["fake_images"] = imagegen.FAKE_IMAGES


def dollars(cents: int) -> str:
    sign = "-" if cents < 0 else ""
    return f"{sign}${abs(cents) / 100:,.2f}"


templates.env.filters["dollars"] = dollars


def user_id(request: Request) -> int:
    return request.state.user_id


def account(request: Request) -> dict:
    """Name, email and balance for the header."""
    uid = request.session.get("user_id")
    balance = 0
    if uid is not None:
        with db.session() as s:
            balance = db.balance_cents(s, uid)
    return {
        "name": request.session.get("name", ""),
        "email": request.session.get("email", ""),
        "balance": balance,
    }


def public_url() -> str:
    """PUBLIC_URL without a trailing slash, with https:// added if it was
    left off ("beanstalk.example.com" alone makes Google reject the
    redirect URI)."""
    import os

    url = os.environ.get("PUBLIC_URL", "").strip().rstrip("/")
    if url and "://" not in url:
        url = "https://" + url
    return url
