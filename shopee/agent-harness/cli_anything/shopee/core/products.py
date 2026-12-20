"""products.py — one product shape for every source.

Every source (Open API, browser capture, a pasted link) is normalised to:

    {
      "item_id": int | None, "shop_id": int | None,
      "name": str, "price": int (VND, lowest), "price_max": int | None,
      "image": str, "shop": str, "shop_type": str,
      "rating": float | None, "sold": int | None,
      "commission_rate": float | None,   # 0.08 == 8 %
      "url": str,                        # plain product page
      "affiliate_url": str,              # s.shopee.vn / shp.ee link, if known
      "source": "api" | "capture" | "url",
    }
"""

from __future__ import annotations

import re
from datetime import date
from typing import Any
from urllib.parse import urlparse

_ITEM_PATTERNS = (
    re.compile(r"-i\.(\d+)\.(\d+)"),              # /Ten-san-pham-i.123.456
    re.compile(r"/product/(\d+)/(\d+)"),          # /product/123/456
    re.compile(r"/[^/]+/(\d+)/(\d+)(?:[/?#]|$)"),  # /shopname/123/456
)


def parse_product_url(url: str) -> dict[str, Any]:
    """Extract shop_id / item_id from a Shopee product URL.

    Short links (s.shopee.vn, shp.ee) carry no ids; they are reported with
    `short: True` and ids set to None.
    """
    parsed = urlparse(url.strip())
    host = (parsed.netloc or "").lower()
    if not ("shopee" in host or host.endswith("shp.ee")):
        raise ValueError(f"Not a Shopee URL: {url}")
    if host.startswith("s.shopee") or host.endswith("shp.ee"):
        return {"shop_id": None, "item_id": None, "short": True, "url": url.strip()}
    for pat in _ITEM_PATTERNS:
        m = pat.search(parsed.path)
        if m:
            shop_id, item_id = int(m.group(1)), int(m.group(2))
            clean = f"{parsed.scheme or 'https'}://{host}/product/{shop_id}/{item_id}"
            return {"shop_id": shop_id, "item_id": item_id, "short": False, "url": clean}
    raise ValueError(f"No shop/item id found in URL: {url}")


def parse_vnd(value: Any) -> int | None:
    """'₫199.000' / '199,000' / '199000.00' / 199000 / '1,2tr' -> int VND."""
    if value is None or value == "":
        return None
    if isinstance(value, (int, float)):
        return int(round(value))
    s = str(value).strip().lower().replace("₫", "").replace("đ", "").replace("vnd", "").strip()
    m = re.match(r"^([\d.,]+)\s*(tr|triệu|k|nghìn)?$", s)
    if not m:
        digits = re.sub(r"[^\d]", "", s)
        return int(digits) if digits else None
    num, unit = m.group(1), m.group(2)
    if unit:
        n = float(num.replace(",", "."))
        return int(round(n * (1_000_000 if unit in ("tr", "triệu") else 1_000)))
    # "199000.00" (API decimal) vs "199.000" (VN thousands separator)
    if re.fullmatch(r"\d+\.\d{1,2}", num):
        return int(round(float(num)))
    return int(re.sub(r"[.,]", "", num))


def parse_count(value: Any) -> int | None:
    """'Đã bán 1,2k' / '10k+' / '3.5tr' / 1234 -> int."""
    if value is None or value == "":
        return None
    if isinstance(value, (int, float)):
        return int(value)
    s = str(value).lower()
    m = re.search(r"([\d]+(?:[.,]\d+)?)\s*(k|tr|m|triệu)?", s)
    if not m:
        return None
    n = float(m.group(1).replace(",", "."))
    mult = {"k": 1_000, "tr": 1_000_000, "triệu": 1_000_000, "m": 1_000_000}.get(m.group(2) or "", 1)
    if mult == 1 and re.fullmatch(r"\d{1,3}([.,]\d{3})+", m.group(1)):
        return int(re.sub(r"[.,]", "", m.group(1)))
    return int(round(n * mult))


def _float(value: Any) -> float | None:
    try:
        return round(float(str(value).replace(",", ".").replace("%", "")), 4)
    except (TypeError, ValueError):
        return None


_SHOP_TYPES = {1: "mall", 2: "star", 4: "star-plus"}


def from_api_node(node: dict[str, Any]) -> dict[str, Any]:
    """Normalise a productOfferV2 node."""
    shop_types = node.get("shopType") or []
    if isinstance(shop_types, int):
        shop_types = [shop_types]
    shop_type = ",".join(_SHOP_TYPES.get(t, str(t)) for t in shop_types)
    item_id = int(node["itemId"]) if node.get("itemId") else None
    shop_id = int(node["shopId"]) if node.get("shopId") else None
    url = node.get("productLink") or (
        f"https://shopee.vn/product/{shop_id}/{item_id}" if item_id and shop_id else "")
    pmax = parse_vnd(node.get("priceMax"))
    pmin = parse_vnd(node.get("priceMin"))
    return {
        "item_id": item_id,
        "shop_id": shop_id,
        "name": (node.get("productName") or "").strip(),
        "price": pmin,
        "price_max": pmax if pmax != pmin else None,
        "image": node.get("imageUrl") or "",
        "shop": node.get("shopName") or "",
        "shop_type": shop_type,
        "rating": _float(node.get("ratingStar")),
        "sold": parse_count(node.get("sales")),
        "commission_rate": _float(node.get("commissionRate")),
        "url": url,
        "affiliate_url": node.get("offerLink") or "",
        "source": "api",
    }


def from_capture(rec: dict[str, Any]) -> dict[str, Any]:
    """Normalise one record produced by the browser capture snippet."""
    ids: dict[str, Any] = {}
    if rec.get("url"):
        try:
            ids = parse_product_url(rec["url"])
        except ValueError:
            ids = {}
    image = (rec.get("image") or "").split("?")[0]
    rate = _float(rec.get("commission"))
    if rate is not None and rate > 1:  # "8%" -> 0.08
        rate = round(rate / 100, 4)
    return {
        "item_id": ids.get("item_id"),
        "shop_id": ids.get("shop_id"),
        "name": (rec.get("name") or "").strip(),
        "price": parse_vnd(rec.get("price")),
        "price_max": None,
        "image": image,
        "shop": rec.get("shop") or "",
        "shop_type": rec.get("shop_type") or "",
        "rating": _float(rec.get("rating")),
        "sold": parse_count(rec.get("sold")),
        "commission_rate": rate,
        "url": ids.get("url") or rec.get("url") or "",
        "affiliate_url": rec.get("affiliate_url") or "",
        "source": "capture",
    }


def to_gift_product(p: dict[str, Any], checked: str | None = None) -> dict[str, Any]:
    """Map a normalised product to the gift website's product schema."""
    out = {
        "name": p["name"],
        "price": p["price"],
        "image": p.get("image") or "",
        "shop": p.get("shop") or "",
        "rating": p.get("rating"),
        "sold": p.get("sold"),
        "affiliate_url": p.get("affiliate_url") or "",
        "price_checked": checked or date.today().isoformat(),
    }
    if p.get("item_id"):
        out["item_id"] = p["item_id"]
        out["shop_id"] = p.get("shop_id")
    return out


def filter_products(products: list[dict[str, Any]], *, min_rating: float | None = None,
                    min_sold: int | None = None, max_price: int | None = None,
                    min_price: int | None = None, mall_only: bool = False) -> list[dict[str, Any]]:
    out = []
    for p in products:
        if min_rating is not None and (p.get("rating") or 0) < min_rating:
            continue
        if min_sold is not None and (p.get("sold") or 0) < min_sold:
            continue
        if max_price is not None and (p.get("price") or 0) > max_price:
            continue
        if min_price is not None and (p.get("price") or 0) < min_price:
            continue
        if mall_only and "mall" not in (p.get("shop_type") or ""):
            continue
        out.append(p)
    return out
