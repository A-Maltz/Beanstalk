"""
Order a printed copy of a finished book (Lulu sandbox).

1. Review: the person pages through the PDF and approves it. Nothing goes
   anywhere before that.
2. Address: they enter where it goes and how fast; Lulu prices printing,
   shipping and tax for that address.
3. Place: the price is taken from their balance, the two print files are
   made (interior with bleed, wraparound cover sized by Lulu), and the print
   job is created. Lulu downloads the files from /print-files/<token>/.
   If Lulu refuses the job, the charge goes straight back on the balance.
4. Status: read back from Lulu; the order can be canceled (and refunded)
   until it goes into production.

The price: a fixed price for the printed book, plus shipping and tax at
exactly what Lulu charges for the chosen address and speed (see pricing.py).
"""

import asyncio
import logging
import re
import secrets

from fastapi import APIRouter, HTTPException, Request
from fastapi.responses import HTMLResponse, RedirectResponse, Response
from sqlalchemy import select

import book
import db
import lulu
import pricing
import ui
from stories import STORIES

log = logging.getLogger("beanstalk.print")
router = APIRouter()

CANCELABLE = {"CREATED", "UNPAID", "PAYMENT_IN_PROGRESS", "PRODUCTION_DELAYED"}
STATUS_TEXT = {
    "CREATED": "Received by the printer",
    "UNPAID": "Received by the printer, waiting for the publisher's payment to Lulu",
    "PAYMENT_IN_PROGRESS": "Being paid for",
    "PRODUCTION_DELAYED": "Waiting to go to production (can still be canceled)",
    "PRODUCTION_READY": "Ready for production",
    "IN_PRODUCTION": "Being printed",
    "SHIPPED": "Shipped",
    "DELIVERED": "Delivered",
    "REJECTED": "Rejected by the printer",
    "CANCELED": "Canceled",
    "ERROR": "Error at the printer",
}
ADDRESS_FIELDS = {
    "name": ("Full name", 60, True),
    "street1": ("Street address", 80, True),
    "street2": ("Apartment, suite (optional)", 80, False),
    "city": ("City", 50, True),
    "state_code": ("State (2 letters, US/Canada)", 3, False),
    "postcode": ("ZIP / postal code", 12, True),
    "country_code": ("Country (2 letters)", 2, True),
    "phone_number": ("Phone (the carrier may need it)", 20, True),
}


def _owned_book(s, book_id: str, uid: int) -> db.Book:
    row = s.get(db.Book, book_id)
    if row is None or row.user_id != uid:
        raise HTTPException(404, "There's no book here.")
    return row


def _owned_order(s, order_id: str, uid: int) -> db.PrintOrder:
    row = s.get(db.PrintOrder, order_id)
    if row is None or row.user_id != uid:
        raise HTTPException(404, "There's no order here.")
    return row


def _title(row: db.Book) -> str:
    return f"{STORIES[row.story].title}, starring {row.about.get('name', '')}"


def _charge(quote: dict) -> int:
    """What the person pays: the printed book, plus shipping and tax at cost."""
    return pricing.PRINT_BOOK_CENTS + pricing.cents_up(quote["shipping"]) + pricing.cents_up(quote["tax"])


# ---------- 1. Review and approve ----------


@router.get("/book/{book_id}/print", response_class=HTMLResponse)
def review(request: Request, book_id: str, msg: str = ""):
    uid = ui.user_id(request)
    with db.session() as s:
        row = _owned_book(s, book_id, uid)
        if not row.pdf:
            return RedirectResponse(f"/book/{book_id}", status_code=303)
        orders = s.scalars(select(db.PrintOrder).where(db.PrintOrder.book_id == book_id)
                           .order_by(db.PrintOrder.created_at.desc())).all()
        context = {
            "book_id": book_id,
            "title": _title(row),
            "name": row.about.get("name", ""),
            "orders": [{"id": o.id, "status": o.status, "lulu": STATUS_TEXT.get(o.lulu_status, o.lulu_status),
                        "when": o.created_at, "price": o.price_cents} for o in orders],
        }
    return ui.templates.TemplateResponse(request, "print_review.html", {
        **context, "account": ui.account(request), "book_price": pricing.PRINT_BOOK_CENTS, "msg": msg,
        "offline": lulu.OFFLINE,
    })


@router.post("/book/{book_id}/print/approve")
async def approve(request: Request, book_id: str):
    uid = ui.user_id(request)
    form = await request.form()
    if form.get("approve") != "yes":
        return RedirectResponse(f"/book/{book_id}/print?msg=approve", status_code=303)
    order_id = secrets.token_hex(16)
    with db.session() as s:
        row = _owned_book(s, book_id, uid)
        if not row.pdf:
            raise HTTPException(409, "This book's PDF isn't ready yet.")
        s.add(db.PrintOrder(id=order_id, user_id=uid, book_id=book_id, status="approved",
                            approved_at=db.now(), token=secrets.token_urlsafe(32),
                            page_count=book.print_page_count(lulu.MIN_PAGES, lulu.PAGE_MULTIPLE)))
        s.commit()
    db.record("print_approved", user_id=uid, book_id=book_id, detail=order_id)
    return RedirectResponse(f"/print/{order_id}", status_code=303)


# ---------- 2 and 3. Address, quote, place ----------


def _order_context(request: Request, s, order: db.PrintOrder) -> dict:
    row = s.get(db.Book, order.book_id)
    balance = db.balance_cents(s, order.user_id)
    quote = order.quote or {}
    return {
        "account": ui.account(request),
        "order": order,
        "book_id": order.book_id,
        "title": _title(row),
        "fields": ADDRESS_FIELDS,
        "address": order.address or {"country_code": "US", "name": request.session.get("name", "")},
        "levels": lulu.SHIPPING_LEVELS,
        "quote": quote,
        "book_price": pricing.PRINT_BOOK_CENTS,
        "shipping_cents": pricing.cents_up(quote["shipping"]) if quote else 0,
        "tax_cents": pricing.cents_up(quote["tax"]) if quote else 0,
        "balance": balance,
        "short": max(0, (order.price_cents or 0) - balance),
        "status_text": STATUS_TEXT.get(order.lulu_status, order.lulu_status),
        "cancelable": order.status == "placed" and order.lulu_status in CANCELABLE,
        "offline": lulu.OFFLINE,
        "package": lulu.POD_PACKAGE,
    }


@router.get("/print/{order_id}", response_class=HTMLResponse)
def order_page(request: Request, order_id: str, error: str = "", msg: str = ""):
    uid = ui.user_id(request)
    with db.session() as s:
        order = _owned_order(s, order_id, uid)
        if order.status == "placed" and order.lulu_id:
            try:
                job = lulu.job(order.lulu_id)
                status = job.get("status") or {}
                order.lulu_status = status.get("name", order.lulu_status)
                order.lulu_message = status.get("message") or ""
                tracking = [u for item in job.get("line_items") or [] for u in item.get("tracking_urls") or []]
                order.tracking = tracking or order.tracking
                s.commit()
            except lulu.LuluError as exc:
                log.warning("order=%s status check failed: %s", order_id, exc)
        context = _order_context(request, s, order)
    return ui.templates.TemplateResponse(request, "print_order.html", {**context, "error": error, "msg": msg})


def _clean_address(form) -> tuple[dict, str | None]:
    address = {}
    for key, (label, limit, required) in ADDRESS_FIELDS.items():
        value = re.sub(r"\s+", " ", str(form.get(key, ""))).strip()[:limit]
        if required and not value:
            return address, f"Please fill in: {label}."
        address[key] = value
    address["country_code"] = address["country_code"].upper()
    address["state_code"] = address["state_code"].upper()
    if not re.fullmatch(r"[A-Z]{2}", address["country_code"]):
        return address, "Country must be a 2-letter code, like US."
    if address["country_code"] in ("US", "CA") and not re.fullmatch(r"[A-Z]{2}", address["state_code"]):
        return address, "Please enter the 2-letter state or province, like NY."
    if address["country_code"] == "US" and not re.fullmatch(r"\d{5}(-\d{4})?", address["postcode"]):
        return address, "A US ZIP code is 5 digits, like 10001."
    if len(re.sub(r"\D", "", address["phone_number"])) < 7:
        return address, "Please enter a phone number the carrier can call."
    return address, None


@router.post("/print/{order_id}/address")
async def save_address(request: Request, order_id: str):
    uid = ui.user_id(request)
    form = await request.form()
    address, problem = _clean_address(form)
    level = str(form.get("level", "MAIL"))
    level = level if level in lulu.SHIPPING_LEVELS else "MAIL"
    with db.session() as s:
        order = _owned_order(s, order_id, uid)
        if order.status not in ("approved", "quoted"):
            return RedirectResponse(f"/print/{order_id}", status_code=303)
        order.address, order.shipping_level = address, level
        address["email"] = request.session.get("email", "")
        if problem:
            s.commit()
            return RedirectResponse(f"/print/{order_id}?error={problem}", status_code=303)
        try:
            quote = await asyncio.to_thread(lulu.quote, order.page_count, address, level)
        except (lulu.LuluError, Exception) as exc:
            log.warning("order=%s quote failed: %s", order_id, exc)
            s.commit()
            return RedirectResponse(f"/print/{order_id}?error=The printer couldn't price that address. {str(exc)[:300]}",
                                    status_code=303)
        order.quote, order.price_cents, order.status = quote, _charge(quote), "quoted"
        s.commit()
    return RedirectResponse(f"/print/{order_id}", status_code=303)


@router.post("/print/{order_id}/edit")
def edit_address(request: Request, order_id: str):
    uid = ui.user_id(request)
    with db.session() as s:
        order = _owned_order(s, order_id, uid)
        if order.status == "quoted":
            order.status = "approved"
            s.commit()
    return RedirectResponse(f"/print/{order_id}", status_code=303)


def _make_files(order_id: str) -> None:
    """Build the interior and cover for printing and keep them on the order."""
    with db.session() as s:
        order = s.get(db.PrintOrder, order_id)
        row = s.get(db.Book, order.book_id)
        story = STORIES[row.story]
        pages = [(p.data, p.layout) for p in sorted(row.pages, key=lambda p: p.number)]
        about, portrait, made = row.about, row.reference_data, row.created_at
        count = order.page_count
    interior = book.build_print_interior(story, pages, about, made, count)
    width, height = lulu.cover_size(count)
    cover = book.build_print_cover(story, about, portrait, width, height)
    with db.session() as s:
        order = s.get(db.PrintOrder, order_id)
        order.interior, order.cover = interior, cover
        s.commit()


def _refund(s, order: db.PrintOrder, reason: str) -> None:
    s.add(db.Transaction(
        user_id=order.user_id, kind="print_refund", amount_cents=order.price_cents, status="completed",
        book_id=order.book_id, description=f"Printed copy refunded: {reason}", processed_at=db.now()))


@router.post("/print/{order_id}/place")
async def place(request: Request, order_id: str):
    uid = ui.user_id(request)
    with db.session() as s:
        order = _owned_order(s, order_id, uid)
        if order.status != "quoted":
            return RedirectResponse(f"/print/{order_id}", status_code=303)
        if db.balance_cents(s, uid) < order.price_cents:
            return RedirectResponse(f"/print/{order_id}?error=Your balance is too low for this order. Add funds below.",
                                    status_code=303)
        # Charge and mark in one transaction, so a double click can't pay twice.
        order.status = "placing"
        s.add(db.Transaction(
            user_id=uid, kind="print", amount_cents=-order.price_cents, status="completed", book_id=order.book_id,
            description=f"Printed copy ordered ({lulu.SHIPPING_LEVELS[order.shipping_level].split(' (')[0].lower()} shipping)"))
        s.commit()
        title, address, level, token, count = (_title(s.get(db.Book, order.book_id)), order.address,
                                               order.shipping_level, order.token, order.page_count)
    base = ui.public_url() or str(request.base_url).rstrip("/")
    try:
        await asyncio.to_thread(_make_files, order_id)
        job = await asyncio.to_thread(
            lulu.create_job, order_id=order_id, title=title, page_count=count,
            interior_url=f"{base}/print-files/{token}/interior.pdf", cover_url=f"{base}/print-files/{token}/cover.pdf",
            address=address, level=level, email=request.session.get("email") or "orders@example.com")
    except Exception as exc:
        log.warning("order=%s failed: %s", order_id, exc)
        with db.session() as s:
            order = s.get(db.PrintOrder, order_id)
            order.status, order.error = "failed", str(exc)[:1000]
            _refund(s, order, "the printer didn't accept the order")
            s.commit()
        db.record("print_failed", user_id=uid, detail=f"{order_id}: {str(exc)[:300]}")
        return RedirectResponse(f"/print/{order_id}", status_code=303)
    with db.session() as s:
        order = s.get(db.PrintOrder, order_id)
        order.status, order.placed_at, order.lulu_id = "placed", db.now(), str(job.get("id"))
        status = job.get("status") or {}
        order.lulu_status, order.lulu_message = status.get("name", "CREATED"), status.get("message") or ""
        s.commit()
    log.info("order=%s placed with Lulu as job %s", order_id, job.get("id"))
    db.record("print_placed", user_id=uid, detail=f"{order_id} -> lulu {job.get('id')}")
    return RedirectResponse(f"/print/{order_id}?msg=placed", status_code=303)


@router.post("/print/{order_id}/cancel")
async def cancel(request: Request, order_id: str):
    uid = ui.user_id(request)
    with db.session() as s:
        order = _owned_order(s, order_id, uid)
        if order.status != "placed" or order.lulu_status not in CANCELABLE:
            return RedirectResponse(f"/print/{order_id}?error=This order can't be canceled any more.", status_code=303)
        try:
            await asyncio.to_thread(lulu.cancel, order.lulu_id)
        except lulu.LuluError as exc:
            return RedirectResponse(f"/print/{order_id}?error=The printer wouldn't cancel it: {str(exc)[:300]}",
                                    status_code=303)
        order.status, order.lulu_status = "canceled", "CANCELED"
        _refund(s, order, "order canceled")
        s.commit()
    db.record("print_canceled", user_id=uid, detail=order_id)
    return RedirectResponse(f"/print/{order_id}?msg=canceled", status_code=303)


# ---------- Files ----------


def _pdf(data: bytes | None, name: str, inline: bool = True) -> Response:
    if not data:
        raise HTTPException(404, "Not made yet.")
    return Response(data, media_type="application/pdf",
                    headers={"Content-Disposition": f'{"inline" if inline else "attachment"}; filename="{name}"'})


@router.get("/print-files/{token}/{which}.pdf")
def print_file(token: str, which: str):
    """Open to anyone with the token: this is how Lulu fetches the files."""
    if which not in ("interior", "cover"):
        raise HTTPException(404)
    with db.session() as s:
        order = s.scalar(select(db.PrintOrder).where(db.PrintOrder.token == token))
        if order is None:
            raise HTTPException(404)
        return _pdf(getattr(order, which), f"{which}.pdf")


@router.get("/print/{order_id}/{which}.pdf")
def own_print_file(request: Request, order_id: str, which: str):
    if which not in ("interior", "cover"):
        raise HTTPException(404)
    with db.session() as s:
        order = _owned_order(s, order_id, ui.user_id(request))
        return _pdf(getattr(order, which), f"print-{which}.pdf")


def orders_for(user_id: int) -> list[dict]:
    with db.session() as s:
        rows = s.scalars(select(db.PrintOrder).where(db.PrintOrder.user_id == user_id,
                                                     db.PrintOrder.status.in_(("placed", "failed", "canceled")))
                         .order_by(db.PrintOrder.created_at.desc())).all()
        return [{"id": o.id, "book_id": o.book_id, "status": o.status, "when": o.placed_at or o.created_at,
                 "lulu": STATUS_TEXT.get(o.lulu_status, o.lulu_status), "price": o.price_cents} for o in rows]
