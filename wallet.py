"""
Money: a prepaid balance funded through Stripe (test mode), $0.99 taken for
every book, refunds, the transaction history, and what each book really
costs to make.

Funding uses Stripe Checkout. A deposit is recorded as pending when the
checkout starts and completed only after Stripe says it's paid: on the
return page, or, if the person closed the tab before coming back, the next
time they open their account (pending checkouts are re-checked). No webhook
is needed, and the Stripe session id is unique in the table, so a deposit
can't be counted twice.

A refund sends money back to the card a deposit came from. It's requested
(the amount is held off the balance at once) and then processed through
Stripe's Refunds API; if Stripe refuses, it's marked failed and the money
is back on the balance.
"""

import logging
import os
import re

import stripe
from fastapi import APIRouter, HTTPException, Request
from fastapi.responses import HTMLResponse, RedirectResponse
from sqlalchemy import func, select

import db
import pricing
import ui

log = logging.getLogger("beanstalk.wallet")
router = APIRouter()

STRIPE_KEY = os.environ.get("STRIPE_SECRET_KEY", "")
if STRIPE_KEY.startswith("sk_live_"):
    raise RuntimeError("This app only runs with a Stripe test key.")
_stripe = stripe.StripeClient(STRIPE_KEY) if STRIPE_KEY else None

# Amounts someone can add, in cents.
TOP_UPS = (500, 1000, 2000)


def _client() -> stripe.StripeClient:
    if _stripe is None:
        raise HTTPException(503, "Payments aren't set up on this server (STRIPE_SECRET_KEY is missing).")
    return _stripe


# ---------- Used by the book pages ----------


def charge_book(s, user_id: int, book_id: str) -> None:
    """Take the price of one book. Call inside the session that creates the
    book, so the book and its charge are saved together or not at all."""
    s.add(db.Transaction(
        user_id=user_id, kind="book", amount_cents=-pricing.BOOK_PRICE_CENTS,
        status="completed", book_id=book_id, description="Book generated",
    ))


def refund_book(user_id: int, book_id: str, reason: str) -> bool:
    """Put a book's price back on the balance, once per book. Returns
    whether anything was refunded."""
    with db.session() as s:
        charged = s.scalar(select(func.count()).select_from(db.Transaction).where(
            db.Transaction.book_id == book_id, db.Transaction.kind == "book"))
        refunded = s.scalar(select(func.count()).select_from(db.Transaction).where(
            db.Transaction.book_id == book_id, db.Transaction.kind == "book_refund"))
        if not charged or refunded:
            return False
        s.add(db.Transaction(
            user_id=user_id, kind="book_refund", amount_cents=pricing.BOOK_PRICE_CENTS,
            status="completed", book_id=book_id, description=f"Book refunded: {reason}",
            processed_at=db.now(),
        ))
        s.commit()
    log.info("book=%s refunded to user=%s: %s", book_id, user_id, reason)
    db.record("book_refund", user_id=user_id, book_id=book_id, detail=reason)
    return True


def book_refunded(s, book_id: str) -> bool:
    return bool(s.scalar(select(func.count()).select_from(db.Transaction).where(
        db.Transaction.book_id == book_id, db.Transaction.kind == "book_refund")))


# ---------- Funding ----------


def _base(request: Request) -> str:
    return ui.public_url() or str(request.base_url).rstrip("/")


@router.post("/wallet/fund")
async def fund(request: Request):
    form = await request.form()
    try:
        amount = int(form.get("amount", 0))
    except ValueError:
        amount = 0
    # A print order can ask for exactly its shortfall and come back to it.
    back = str(form.get("next", ""))
    back = back if re.fullmatch(r"/print/[0-9a-f]{32}", back) else ""
    if amount not in TOP_UPS and not (back and 100 <= amount <= 20000):
        raise HTTPException(400, "Pick one of the amounts shown.")
    uid = ui.user_id(request)
    base = _base(request)
    checkout = _client().v1.checkout.sessions.create(params={
        "mode": "payment",
        "line_items": [{
            "quantity": 1,
            "price_data": {
                "currency": "usd",
                "unit_amount": amount,
                "product_data": {"name": "Beanstalk Me credit"},
            },
        }],
        "client_reference_id": str(uid),
        "customer_email": request.session.get("email") or None,
        "metadata": {"user_id": str(uid)},
        "success_url": f"{base}/wallet/return?session_id={{CHECKOUT_SESSION_ID}}" + (f"&next={back}" if back else ""),
        "cancel_url": f"{base}{back}" if back else f"{base}/wallet?msg=canceled",
    })
    with db.session() as s:
        s.add(db.Transaction(
            user_id=uid, kind="deposit", amount_cents=amount, status="pending",
            stripe_id=checkout.id, description="Added funds (card, Stripe test mode)",
        ))
        s.commit()
    log.info("user=%s started checkout %s for %s", uid, checkout.id, ui.dollars(amount))
    return RedirectResponse(checkout.url, status_code=303)


def _settle(s, tx: db.Transaction) -> None:
    """Ask Stripe what happened to a pending deposit and record it."""
    checkout = _client().v1.checkout.sessions.retrieve(tx.stripe_id)
    if checkout.client_reference_id != str(tx.user_id):
        return
    if checkout.payment_status == "paid":
        tx.status, tx.processed_at = "completed", db.now()
        tx.payment_intent = checkout.payment_intent
        log.info("user=%s deposit %s completed", tx.user_id, ui.dollars(tx.amount_cents))
        db.record("deposit", user_id=tx.user_id, detail=f"{tx.amount_cents} cents, {tx.stripe_id}")
    elif checkout.status == "expired":
        tx.status, tx.processed_at = "failed", db.now()
        tx.description += " - checkout expired"


def settle_pending(user_id: int) -> None:
    with db.session() as s:
        pending = s.scalars(select(db.Transaction).where(
            db.Transaction.user_id == user_id, db.Transaction.kind == "deposit",
            db.Transaction.status == "pending")).all()
        for tx in pending[:5]:
            try:
                _settle(s, tx)
            except Exception:
                log.exception("Couldn't check checkout %s", tx.stripe_id)
        s.commit()


@router.get("/wallet/return")
def fund_return(request: Request, session_id: str = "", next: str = ""):
    uid = ui.user_id(request)
    with db.session() as s:
        tx = s.scalar(select(db.Transaction).where(db.Transaction.stripe_id == session_id))
        if tx is None or tx.user_id != uid:
            return RedirectResponse("/wallet?msg=unknown", status_code=303)
        if tx.status == "pending":
            _settle(s, tx)
            s.commit()
        status = tx.status
    if re.fullmatch(r"/print/[0-9a-f]{32}", next) and status == "completed":
        return RedirectResponse(next, status_code=303)
    return RedirectResponse(f"/wallet?msg={'funded' if status == 'completed' else 'pending'}", status_code=303)


# ---------- Refunds to the card ----------


def _refundable(s, deposit: db.Transaction) -> int:
    already = s.scalar(
        select(func.coalesce(func.sum(db.Transaction.amount_cents), 0)).where(
            db.Transaction.refund_of == deposit.id, db.Transaction.status.in_(db.COUNTED))
    ) or 0
    return deposit.amount_cents + already  # refunds are negative


@router.post("/wallet/refund/{tx_id}")
def refund(request: Request, tx_id: int):
    uid = ui.user_id(request)
    with db.session() as s:
        deposit = s.get(db.Transaction, tx_id)
        if deposit is None or deposit.user_id != uid or deposit.kind != "deposit" or deposit.status != "completed":
            raise HTTPException(404, "There's no deposit here to refund.")
        amount = min(_refundable(s, deposit), db.balance_cents(s, uid))
        if amount <= 0:
            return RedirectResponse("/wallet?msg=nothing", status_code=303)
        # 1. Requested: held off the balance straight away.
        tx = db.Transaction(
            user_id=uid, kind="refund", amount_cents=-amount, status="requested",
            refund_of=deposit.id, description=f"Refund to card of the {deposit.created_at:%b} {deposit.created_at.day} deposit",
        )
        s.add(tx)
        s.commit()
        log.info("user=%s requested refund of %s from deposit %s", uid, ui.dollars(amount), deposit.id)
        db.record("refund_requested", user_id=uid, detail=f"{amount} cents of deposit {deposit.id}")

        # 2. Processed through Stripe.
        try:
            result = _client().v1.refunds.create(params={
                "payment_intent": deposit.payment_intent,
                "amount": amount,
                "metadata": {"user_id": str(uid), "transaction_id": str(tx.id)},
            })
            tx.status, tx.stripe_id = ("completed" if result.status in ("succeeded", "pending") else "failed"), result.id
        except stripe.StripeError as exc:
            log.warning("user=%s refund failed: %s", uid, exc)
            tx.status, tx.description = "failed", tx.description + f" - Stripe refused: {exc.user_message or exc}"
        tx.processed_at = db.now()
        s.commit()
        status = tx.status
    db.record("refund_" + status, user_id=uid, detail=f"{amount} cents")
    return RedirectResponse(f"/wallet?msg=refund_{status}", status_code=303)


# ---------- The account page: balance + history ----------

MESSAGES = {
    "funded": "Payment received. Your balance is updated.",
    "pending": "Stripe hasn't confirmed the payment yet. It will show here once it does.",
    "canceled": "Payment canceled. Nothing was charged.",
    "refund_completed": "Refund processed. The money is on its way back to your card.",
    "refund_failed": "Stripe couldn't process that refund, so the money is back on your balance.",
    "nothing": "There's nothing left to refund from that deposit.",
    "unknown": "We couldn't find that payment.",
    "low": "Your balance is too low for a book. Add funds to continue.",
}


@router.get("/wallet", response_class=HTMLResponse)
def wallet_page(request: Request, msg: str = ""):
    uid = ui.user_id(request)
    settle_pending(uid)
    with db.session() as s:
        rows = s.scalars(select(db.Transaction).where(db.Transaction.user_id == uid)
                         .order_by(db.Transaction.created_at, db.Transaction.id)).all()
        refundable = {tx.id: _refundable(s, tx) for tx in rows if tx.kind == "deposit" and tx.status == "completed"}
        balance = db.balance_cents(s, uid)
        books = {b.id: b.about.get("name", "") for b in s.scalars(
            select(db.Book).where(db.Book.user_id == uid)).all()}

    running, history = 0, []
    for tx in rows:
        counted = tx.status in db.COUNTED
        if counted:
            running += tx.amount_cents
        history.append({
            "id": tx.id,
            "when": tx.created_at,
            "kind": tx.kind,
            "description": tx.description,
            "book_id": tx.book_id,
            "book_name": books.get(tx.book_id, ""),
            "amount": tx.amount_cents,
            "status": tx.status,
            "counted": counted,
            "balance_after": running if counted else None,
            "refundable": min(refundable.get(tx.id, 0), balance),
            "stripe_id": tx.stripe_id,
        })
    history.reverse()
    return ui.templates.TemplateResponse(request, "wallet.html", {
        "account": ui.account(request),
        "balance": balance,
        "history": history,
        "top_ups": TOP_UPS,
        "price": pricing.BOOK_PRICE_CENTS,
        "message": MESSAGES.get(msg, ""),
        "stripe_ready": _stripe is not None,
    })


# ---------- What a book costs to make ----------


def book_costs(book_ids: list[str] | None = None) -> dict[str, dict]:
    """Per book: total dollars, and calls/dollars per purpose. Recomputed
    from stored tokens, so corrected rates in pricing.py apply to old calls."""
    with db.session() as s:
        query = select(db.ApiCall).where(db.ApiCall.book_id.is_not(None))
        if book_ids is not None:
            query = query.where(db.ApiCall.book_id.in_(book_ids))
        calls = s.scalars(query).all()
    out: dict[str, dict] = {}
    for call in calls:
        dollars = pricing.cost(call.model, call.input_tokens, call.output_tokens, call.images, call.image_tokens)
        book = out.setdefault(call.book_id, {"total": 0.0, "calls": 0, "fake": False, "by": {}})
        book["total"] += dollars
        book["calls"] += 1
        book["fake"] |= call.fake
        purpose = call.purpose + (" (retry)" if call.attempt > 1 else "")
        if not call.ok:
            purpose += " (failed)"
        slot = book["by"].setdefault(purpose, {"calls": 0, "dollars": 0.0})
        slot["calls"] += 1
        slot["dollars"] += dollars
    return out


@router.get("/costs", response_class=HTMLResponse)
def costs_page(request: Request):
    uid = ui.user_id(request)
    with db.session() as s:
        finished = s.scalars(select(db.Book).where(db.Book.status == "ready")).all()
        mine = [b for b in finished if b.user_id == uid]
        finished_ids = [b.id for b in finished]
        meta = {b.id: {"name": b.about.get("name", ""), "story": getattr(b, "story", ""), "created": b.created_at} for b in mine}

    costs = book_costs(finished_ids)
    totals = [c["total"] for c in costs.values()]
    average = sum(totals) / len(totals) if totals else 0.0
    by_purpose: dict[str, dict] = {}
    for c in costs.values():
        for purpose, slot in c["by"].items():
            agg = by_purpose.setdefault(purpose, {"calls": 0, "dollars": 0.0})
            agg["calls"] += slot["calls"]
            agg["dollars"] += slot["dollars"]
    n = max(1, len(costs))
    breakdown = sorted(
        ({"purpose": p, "calls": v["calls"] / n, "dollars": v["dollars"] / n} for p, v in by_purpose.items()),
        key=lambda r: -r["dollars"],
    )
    price = pricing.BOOK_PRICE_CENTS / 100
    my_rows = sorted(
        ({"id": bid, **meta[bid], **costs.get(bid, {"total": 0.0, "calls": 0, "fake": False})} for bid in meta),
        key=lambda r: r["created"], reverse=True,
    )
    return ui.templates.TemplateResponse(request, "costs.html", {
        "account": ui.account(request),
        "books_counted": len(costs),
        "average": average,
        "price": price,
        "margin": price - average,
        "breakdown": breakdown,
        "my_rows": my_rows,
        "any_fake": any(c["fake"] for c in costs.values()),
        "rates": pricing.RATES,
    })
