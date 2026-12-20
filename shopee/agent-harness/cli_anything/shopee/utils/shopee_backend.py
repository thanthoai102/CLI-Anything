"""shopee_backend.py — Shopee Affiliate Open API client (GraphQL).

Standard library only. Credentials come from the environment:

    SHOPEE_AFFILIATE_APP_ID   AppID shown at affiliate.shopee.<tld>/open_api
    SHOPEE_AFFILIATE_SECRET   Secret key from the same page
    SHOPEE_AFFILIATE_REGION   vn (default), th, my, ph, sg, id, tw, br
    SHOPEE_AFFILIATE_ENDPOINT optional full URL override (tests, proxies)

Auth (per Shopee's Open API docs):
    Signature = SHA256(AppId + Timestamp + Payload + Secret)   (hex digest)
    Authorization: SHA256 Credential=<AppId>, Timestamp=<ts>, Signature=<sig>
where Payload is the exact JSON request body and Timestamp is Unix seconds.

Access to the Open API must be granted by Shopee per affiliate account.
Error 10035 means the account has not been granted access yet.
"""

from __future__ import annotations

import hashlib
import json
import os
import time
import urllib.error
import urllib.request
from typing import Any

REGION_HOSTS = {
    "vn": "open-api.affiliate.shopee.vn",
    "th": "open-api.affiliate.shopee.co.th",
    "my": "open-api.affiliate.shopee.com.my",
    "ph": "open-api.affiliate.shopee.ph",
    "sg": "open-api.affiliate.shopee.sg",
    "id": "open-api.affiliate.shopee.co.id",
    "tw": "open-api.affiliate.shopee.tw",
    "br": "open-api.affiliate.shopee.com.br",
}

ERROR_HINTS = {
    10020: "Auth failed (signature, timestamp or credential). Check AppID/secret and system clock.",
    10030: "Rate limit exceeded. Wait and retry more slowly.",
    10031: "Access denied.",
    10032: "Invalid affiliate id.",
    10033: "Affiliate account is frozen.",
    10034: "Affiliate id is blacklisted.",
    10035: "This account has no Open API access yet. Request it from Shopee "
           "(affiliate.shopee.vn > Open API) or use the browser capture workflow.",
    11000: "Business error.",
    11001: "Invalid parameters.",
    11002: "Account binding error.",
}

# productOfferV2 sortType values
SORT_TYPES = {
    "relevance": 1,
    "sales": 2,
    "price-desc": 3,
    "price-asc": 4,
    "commission": 5,
}

PRODUCT_FIELDS = (
    "itemId productName shopId shopName shopType priceMin priceMax "
    "priceDiscountRate sales ratingStar imageUrl productLink offerLink "
    "commissionRate commission periodStartTime periodEndTime"
)


class ShopeeAPIError(RuntimeError):
    """Raised for transport or GraphQL errors, with a readable hint."""

    def __init__(self, message: str, code: int | None = None):
        super().__init__(message)
        self.code = code


def get_credentials() -> tuple[str, str]:
    app_id = os.environ.get("SHOPEE_AFFILIATE_APP_ID", "").strip()
    secret = os.environ.get("SHOPEE_AFFILIATE_SECRET", "").strip()
    if not app_id or not secret:
        raise ShopeeAPIError(
            "SHOPEE_AFFILIATE_APP_ID / SHOPEE_AFFILIATE_SECRET are not set.\n"
            "They appear at https://affiliate.shopee.vn/open_api once Shopee grants "
            "Open API access. Until then use: cli-anything-shopee capture script"
        )
    return app_id, secret


def get_endpoint() -> str:
    override = os.environ.get("SHOPEE_AFFILIATE_ENDPOINT", "").strip()
    if override:
        return override
    region = os.environ.get("SHOPEE_AFFILIATE_REGION", "vn").strip().lower() or "vn"
    host = REGION_HOSTS.get(region)
    if not host:
        raise ShopeeAPIError(f"Unknown region '{region}'. Use one of: {', '.join(REGION_HOSTS)}")
    return f"https://{host}/graphql"


def sign(app_id: str, timestamp: int, payload: str, secret: str) -> str:
    """Return the hex SHA256 signature Shopee expects."""
    raw = f"{app_id}{timestamp}{payload}{secret}".encode("utf-8")
    return hashlib.sha256(raw).hexdigest()


def build_request(query: str, variables: dict[str, Any] | None = None,
                  app_id: str | None = None, secret: str | None = None,
                  timestamp: int | None = None) -> tuple[bytes, dict[str, str]]:
    """Build (body, headers). The body bytes are exactly what was signed."""
    if app_id is None or secret is None:
        app_id, secret = get_credentials()
    body: dict[str, Any] = {"query": query}
    if variables:
        body["variables"] = variables
    payload = json.dumps(body, separators=(",", ":"), ensure_ascii=False)
    ts = int(time.time()) if timestamp is None else int(timestamp)
    sig = sign(app_id, ts, payload, secret)
    headers = {
        "Content-Type": "application/json",
        "Authorization": f"SHA256 Credential={app_id}, Timestamp={ts}, Signature={sig}",
    }
    return payload.encode("utf-8"), headers


def graphql(query: str, variables: dict[str, Any] | None = None,
            timeout: float = 20.0) -> dict[str, Any]:
    """POST a GraphQL query and return its `data` dict."""
    body, headers = build_request(query, variables)
    req = urllib.request.Request(get_endpoint(), data=body, headers=headers, method="POST")
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            raw = resp.read().decode("utf-8")
    except urllib.error.HTTPError as exc:
        raise ShopeeAPIError(f"HTTP {exc.code} from Shopee Open API: {exc.reason}") from exc
    except urllib.error.URLError as exc:
        raise ShopeeAPIError(f"Cannot reach Shopee Open API: {exc.reason}") from exc

    try:
        doc = json.loads(raw)
    except json.JSONDecodeError as exc:
        raise ShopeeAPIError(f"Non-JSON response: {raw[:200]}") from exc

    errors = doc.get("errors") or []
    if errors:
        err = errors[0]
        code = (err.get("extensions") or {}).get("code")
        msg = err.get("message", "unknown error")
        hint = ERROR_HINTS.get(code, "")
        raise ShopeeAPIError(f"[{code}] {msg}" + (f"\n{hint}" if hint else ""), code=code)
    return doc.get("data") or {}


# ---------------------------------------------------------------------------
# High-level queries
# ---------------------------------------------------------------------------

def _gql_str(value: str) -> str:
    return json.dumps(value, ensure_ascii=False)


def product_offers(keyword: str | None = None, *, shop_id: int | None = None,
                   item_id: int | None = None, sort: str = "relevance",
                   page: int = 1, limit: int = 10) -> dict[str, Any]:
    """Query productOfferV2. Returns {"nodes": [...], "pageInfo": {...}}."""
    args = [f"sortType:{SORT_TYPES.get(sort, 1)}", f"page:{int(page)}", f"limit:{int(limit)}"]
    if keyword:
        args.append(f"keyword:{_gql_str(keyword)}")
    if shop_id:
        args.append(f"shopId:{int(shop_id)}")
    if item_id:
        args.append(f"itemId:{int(item_id)}")
    query = (
        "{productOfferV2(" + ",".join(args) + "){nodes{" + PRODUCT_FIELDS + "}"
        "pageInfo{page limit hasNextPage}}}"
    )
    data = graphql(query)
    return data.get("productOfferV2") or {"nodes": [], "pageInfo": {}}


def short_link(origin_url: str, sub_ids: list[str] | None = None) -> str:
    """Create an affiliate short link (s.shopee.vn/...) for any Shopee URL."""
    subs = ",".join(_gql_str(s) for s in (sub_ids or [])[:5])
    query = (
        "mutation{generateShortLink(input:{originUrl:" + _gql_str(origin_url)
        + (f",subIds:[{subs}]" if subs else "") + "}){shortLink}}"
    )
    data = graphql(query)
    return ((data.get("generateShortLink") or {}).get("shortLink")) or ""


def check_connectivity() -> dict[str, Any]:
    """Tiny productOfferV2 call to verify credentials and access."""
    try:
        product_offers("a", limit=1)
        return {"ok": True, "message": f"Open API reachable at {get_endpoint()}"}
    except ShopeeAPIError as exc:
        return {"ok": False, "code": exc.code, "message": str(exc)}
