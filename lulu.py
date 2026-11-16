"""
Lulu's print-on-demand API: prices a book, sizes its cover, creates the
print job, and reads back its status. Sandbox only; jobs there are never
printed or shipped.

    LULU_CLIENT_KEY / LULU_CLIENT_SECRET   from developers.sandbox.lulu.com
    LULU_API                               defaults to https://api.sandbox.lulu.com
    LULU_POD_PACKAGE                       the product: 11 x 8.5 in landscape,
                                           full color, standard, paperback
                                           (perfect bound, 80# coated, gloss)
    LULU_MIN_PAGES / LULU_PAGE_MULTIPLE    what that binding needs

Without keys, OFFLINE is true: quotes are estimates and orders get a fake
id, so the flow can be tried locally; the order page says so plainly.
"""

import logging
import os
import time

import httpx

log = logging.getLogger("beanstalk.lulu")

API = os.environ.get("LULU_API", "https://api.sandbox.lulu.com").rstrip("/")
if "sandbox" not in API and os.environ.get("LULU_ALLOW_PRODUCTION") != "1":
    raise RuntimeError("Lulu is sandbox-only here: LULU_API must be the sandbox.")
KEY = os.environ.get("LULU_CLIENT_KEY", "")
SECRET = os.environ.get("LULU_CLIENT_SECRET", "")
OFFLINE = not (KEY and SECRET)
POD_PACKAGE = os.environ.get("LULU_POD_PACKAGE", "1100X0850.FC.STD.PB.080CW444.GXX")
MIN_PAGES = int(os.environ.get("LULU_MIN_PAGES", "32"))
PAGE_MULTIPLE = int(os.environ.get("LULU_PAGE_MULTIPLE", "2"))
SHIPPING_LEVELS = {
    "MAIL": "Standard mail (slowest, no tracking)",
    "PRIORITY_MAIL": "Priority mail",
    "GROUND_HD": "Ground, home delivery (tracked)",
    "EXPEDITED": "Expedited",
    "EXPRESS": "Express",
}

_token: tuple[str, float] | None = None


class LuluError(Exception):
    pass


def _auth() -> str:
    global _token
    if _token and _token[1] > time.time() + 30:
        return _token[0]
    response = httpx.post(
        f"{API}/auth/realms/glasstree/protocol/openid-connect/token",
        data={"grant_type": "client_credentials"},
        auth=(KEY, SECRET),
        timeout=20,
    )
    if response.status_code != 200:
        raise LuluError(f"Lulu sign-in failed ({response.status_code}): {response.text[:300]}")
    body = response.json()
    _token = (body["access_token"], time.time() + body.get("expires_in", 300))
    return _token[0]


def _call(method: str, path: str, body: dict | None = None) -> dict:
    started = time.perf_counter()
    response = httpx.request(method, f"{API}{path}", json=body, timeout=60,
                             headers={"Authorization": f"Bearer {_auth()}"})
    log.info("lulu %s %s -> %s %.0fms", method, path, response.status_code, (time.perf_counter() - started) * 1000)
    if response.status_code >= 400:
        raise LuluError(_explain(response))
    return response.json() if response.content else {}


def _explain(response: httpx.Response) -> str:
    """Lulu's validation errors as one readable line."""
    try:
        body = response.json()
    except ValueError:
        return f"Lulu said {response.status_code}: {response.text[:300]}"
    parts = []

    def walk(value, where=""):
        if isinstance(value, dict):
            for k, v in value.items():
                walk(v, f"{where}.{k}" if where else k)
        elif isinstance(value, list):
            for v in value:
                walk(v, where)
        else:
            parts.append(f"{where}: {value}" if where else str(value))

    walk(body)
    return f"Lulu said {response.status_code}: " + "; ".join(parts)[:500]


def lulu_address(address: dict) -> dict:
    out = {
        "name": address["name"], "street1": address["street1"], "city": address["city"],
        "postcode": address["postcode"], "country_code": address["country_code"],
        "phone_number": address["phone_number"],
    }
    for key in ("street2", "state_code", "email"):
        if address.get(key):
            out[key] = address[key]
    return out


def quote(page_count: int, address: dict, level: str) -> dict:
    """Printing, shipping, fees and tax for one copy, in dollars."""
    if OFFLINE:
        # Rough figures for an 11 x 8.5 in 32-page color paperback, only for
        # trying the flow without a Lulu account.
        print_cost = 0.02 * page_count + 3.0
        shipping = {"MAIL": 4.49, "PRIORITY_MAIL": 9.99, "GROUND_HD": 7.99, "EXPEDITED": 16.99, "EXPRESS": 29.99}[level]
        tax = round((print_cost + shipping) * 0.0, 2)
        return {"print": round(print_cost, 2), "shipping": shipping, "fees": 0.75, "tax": tax,
                "total": round(print_cost + shipping + 0.75 + tax, 2), "currency": "USD", "offline": True,
                "warnings": []}
    body = _call("POST", "/print-job-cost-calculations/", {
        "line_items": [{"page_count": page_count, "pod_package_id": POD_PACKAGE, "quantity": 1}],
        "shipping_address": {k: v for k, v in lulu_address(address).items() if k not in ("name", "email")},
        "shipping_option": level,
    })
    fees = sum(float(f.get("total_cost_incl_tax") or f.get("total_cost_excl_tax") or 0) for f in body.get("fees") or [])
    line = (body.get("line_item_costs") or [{}])[0]
    return {
        "print": float(line.get("total_cost_excl_tax") or 0),
        "shipping": float((body.get("shipping_cost") or {}).get("total_cost_excl_tax") or 0),
        "fees": fees,
        "tax": float(body.get("total_tax") or 0),
        "total": float(body["total_cost_incl_tax"]),
        "currency": body.get("currency", "USD"),
        "offline": False,
        "warnings": body.get("shipping_address", {}).get("warnings") or [],
    }


def cover_size(page_count: int) -> tuple[float, float]:
    """The full wraparound cover in points (back + spine + front, with bleed)."""
    if OFFLINE:
        spine = 0.25 * 72
        return 2 * (11 * 72 + 9) + spine, 8.5 * 72 + 18
    body = _call("POST", "/cover-dimensions/", {
        "pod_package_id": POD_PACKAGE, "interior_page_count": page_count, "unit": "pt"})
    return float(body["width"]), float(body["height"])


def create_job(*, order_id: str, title: str, page_count: int, interior_url: str, cover_url: str,
               address: dict, level: str, email: str) -> dict:
    if OFFLINE:
        return {"id": f"offline-{order_id[:8]}", "status": {"name": "CREATED", "message": "Offline test: no Lulu account is configured, so nothing was sent."}}
    return _call("POST", "/print-jobs/", {
        "contact_email": email,
        "external_id": order_id,
        "line_items": [{
            "external_id": order_id,
            "title": title[:255],
            "quantity": 1,
            "printable_normalization": {
                "pod_package_id": POD_PACKAGE,
                "cover": {"source_url": cover_url},
                "interior": {"source_url": interior_url},
            },
        }],
        "shipping_address": lulu_address(address),
        "shipping_level": level,
    })


def job(job_id: str) -> dict:
    if OFFLINE or job_id.startswith("offline-"):
        return {"status": {"name": "CREATED", "message": "Offline test order."}}
    return _call("GET", f"/print-jobs/{job_id}/")


def cancel(job_id: str) -> dict:
    if OFFLINE or job_id.startswith("offline-"):
        return {"name": "CANCELED"}
    return _call("PUT", f"/print-jobs/{job_id}/status/", {"name": "CANCELED"})
