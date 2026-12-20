"""catalog.py — push Shopee products into your own site's JSON catalog.

Expected shape (extra keys are preserved untouched):

    {"categories": [{"id": "nuoc-hoa", "name": "...", "products": [
        {"name", "price", "image", "shop", "rating", "sold",
         "affiliate_url", "price_checked", "item_id"?, "shop_id"?}
    ]}]}
"""

from __future__ import annotations

import json
import os
import shutil
import tempfile
from datetime import date, timedelta
from pathlib import Path
from typing import Any

from cli_anything.shopee.core.products import to_gift_product


def load(path: str | Path) -> dict[str, Any]:
    data = json.loads(Path(path).read_text(encoding="utf-8"))
    if not isinstance(data.get("categories"), list):
        raise ValueError(f"{path}: missing top-level 'categories' list")
    return data


def save(path: str | Path, data: dict[str, Any], backup: bool = True) -> None:
    """Atomic write; keeps one `.bak` copy of the previous file."""
    path = Path(path)
    if backup and path.exists():
        shutil.copy2(path, path.with_suffix(path.suffix + ".bak"))
    fd, tmp = tempfile.mkstemp(dir=str(path.parent), prefix=".catalog-", suffix=".json")
    with os.fdopen(fd, "w", encoding="utf-8") as fh:
        json.dump(data, fh, ensure_ascii=False, indent=2)
        fh.write("\n")
    os.replace(tmp, path)


def find_category(data: dict[str, Any], cat_id: str) -> dict[str, Any]:
    for c in data["categories"]:
        if c.get("id") == cat_id:
            c.setdefault("products", [])
            return c
    ids = ", ".join(c.get("id", "?") for c in data["categories"])
    raise KeyError(f"No category '{cat_id}'. Available: {ids}")


def list_categories(data: dict[str, Any]) -> list[dict[str, Any]]:
    return [{
        "id": c.get("id"),
        "name": c.get("name"),
        "products": len(c.get("products") or []),
        "search_keywords": c.get("search_keywords") or [],
    } for c in data["categories"]]


def _key(p: dict[str, Any]) -> str:
    if p.get("item_id"):
        return f"id:{p['item_id']}"
    return "name:" + " ".join((p.get("name") or "").lower().split())


def add_products(data: dict[str, Any], cat_id: str, products: list[dict[str, Any]],
                 checked: str | None = None, require_affiliate: bool = True) -> dict[str, Any]:
    """Add or update products in one category. Returns a change report."""
    cat = find_category(data, cat_id)
    existing = {_key(p): p for p in cat["products"]}
    added, updated, skipped = [], [], []
    for p in products:
        gp = to_gift_product(p, checked)
        if require_affiliate and not gp["affiliate_url"]:
            skipped.append({"name": gp["name"], "reason": "no affiliate_url"})
            continue
        k = _key(gp)
        if k in existing:
            old = existing[k]
            before = old.get("price")
            # keep hand-written fields, refresh the volatile ones
            for f in ("price", "rating", "sold", "price_checked", "image", "item_id", "shop_id"):
                if gp.get(f) not in (None, ""):
                    old[f] = gp[f]
            updated.append({"name": gp["name"], "old_price": before, "price": gp["price"]})
        else:
            cat["products"].append(gp)
            existing[k] = gp
            added.append({"name": gp["name"], "price": gp["price"]})
    return {"category": cat_id, "added": added, "updated": updated, "skipped": skipped}


def stale_products(data: dict[str, Any], days: int = 14,
                   today: date | None = None) -> list[dict[str, Any]]:
    """Products whose price_checked is older than `days` (or missing)."""
    limit = (today or date.today()) - timedelta(days=days)
    out = []
    for c in data["categories"]:
        for p in c.get("products") or []:
            raw = p.get("price_checked") or ""
            try:
                d = date.fromisoformat(raw)
            except ValueError:
                d = None
            if d is None or d < limit:
                out.append({"category": c.get("id"), "name": p.get("name"),
                            "price_checked": raw or None, "affiliate_url": p.get("affiliate_url")})
    return out


def empty_categories(data: dict[str, Any]) -> list[str]:
    return [c.get("id") for c in data["categories"] if not c.get("products")]


def remove_product(data: dict[str, Any], cat_id: str, match: str) -> list[str]:
    """Remove products whose name contains `match` (case-insensitive) or whose item_id equals it."""
    cat = find_category(data, cat_id)
    keep, removed = [], []
    for p in cat["products"]:
        if str(p.get("item_id")) == match or match.lower() in (p.get("name") or "").lower():
            removed.append(p.get("name"))
        else:
            keep.append(p)
    cat["products"] = keep
    return removed
