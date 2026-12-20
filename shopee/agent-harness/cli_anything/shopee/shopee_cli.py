"""shopee_cli.py — agent-native CLI for Shopee product data + affiliate links.

Two data sources:
  * Shopee Affiliate Open API (official, needs AppID/secret granted by Shopee)
  * browser capture (read-only snippet run in the user's own logged-in tab)

and one sink: your site's JSON catalog (categories[].products[]).

Usage:
    cli-anything-shopee status
    cli-anything-shopee search "nến thơm" --sort sales --min-rating 4.7 --save nen.json
    cli-anything-shopee item https://shopee.vn/...-i.123.456
    cli-anything-shopee link https://shopee.vn/product/123/456 --sub-id web
    cli-anything-shopee capture script
    cli-anything-shopee capture import captured.json --save nen.json
    cli-anything-shopee catalog list data/gifts.json
    cli-anything-shopee catalog add data/gifts.json nen-thom --from nen.json --pick 1,3
    cli-anything-shopee catalog stale data/gifts.json --days 14
    cli-anything-shopee --json search "son môi" -n 5
    cli-anything-shopee            # REPL
"""

from __future__ import annotations

import functools
import json
import sys
from datetime import date
from pathlib import Path
from typing import Any
from urllib.parse import urlparse

import click

from cli_anything.shopee.core import capture as capture_core
from cli_anything.shopee.core import catalog as catalog_core
from cli_anything.shopee.core.products import (
    filter_products, from_api_node, parse_product_url,
)
from cli_anything.shopee.utils import shopee_backend as api

VERSION = "1.0.0"
_json_output: bool = False


# ---------------------------------------------------------------------------
# Output helpers
# ---------------------------------------------------------------------------

def _out(data: Any) -> None:
    if _json_output:
        click.echo(json.dumps(data, indent=2, ensure_ascii=False, default=str))
    else:
        _pretty(data)


def _fmt_vnd(v: Any) -> str:
    return f"{int(v):,}₫".replace(",", ".") if isinstance(v, (int, float)) else "?"


def _print_products(products: list[dict[str, Any]]) -> None:
    if not products:
        click.echo("No products.")
        return
    for i, p in enumerate(products, 1):
        click.echo(f"{i:>2}. {p.get('name')}")
        bits = [_fmt_vnd(p.get("price"))]
        if p.get("rating"):
            bits.append(f"★{p['rating']}")
        if p.get("sold") is not None:
            bits.append(f"đã bán {p['sold']}")
        if p.get("commission_rate"):
            bits.append(f"hoa hồng {p['commission_rate'] * 100:.1f}%")
        if p.get("shop"):
            bits.append(p["shop"] + (f" [{p['shop_type']}]" if p.get("shop_type") else ""))
        click.echo("    " + " · ".join(bits))
        click.echo(f"    {p.get('affiliate_url') or p.get('url') or '(no link)'}")


def _pretty(data: Any) -> None:
    if isinstance(data, dict) and "products" in data and isinstance(data["products"], list):
        _print_products(data["products"])
        for k, v in data.items():
            if k != "products":
                click.echo(f"{k}: {v}")
    elif isinstance(data, dict):
        for k, v in data.items():
            if isinstance(v, (list, dict)):
                v = json.dumps(v, ensure_ascii=False)
            click.echo(f"{k}: {v}")
    elif isinstance(data, list):
        for item in data:
            if isinstance(item, dict):
                click.echo(" · ".join(f"{k}={v}" for k, v in item.items()))
            else:
                click.echo(str(item))
    else:
        click.echo(str(data))


def _err(msg: str) -> None:
    if _json_output:
        click.echo(json.dumps({"ok": False, "error": msg}, ensure_ascii=False), err=True)
    else:
        click.echo(f"Error: {msg}", err=True)


def _handle_errors(fn):
    @functools.wraps(fn)
    def wrapper(*args, **kwargs):
        try:
            return fn(*args, **kwargs)
        except (api.ShopeeAPIError, ValueError, KeyError, FileNotFoundError) as exc:
            _err(str(exc).strip("'\""))
            sys.exit(1)
    return wrapper


def _save_products(path: str, products: list[dict[str, Any]], meta: dict[str, Any]) -> None:
    Path(path).write_text(json.dumps({**meta, "products": products}, ensure_ascii=False, indent=2) + "\n",
                          encoding="utf-8")


def _load_products(path: str) -> list[dict[str, Any]]:
    """Read a products file written by --save, or a raw capture file."""
    raw = json.loads(Path(path).read_text(encoding="utf-8"))
    items = raw.get("products") if isinstance(raw, dict) else raw
    if isinstance(items, list) and items and isinstance(items[0], dict) and "source" in items[0]:
        return items
    return capture_core.load_capture(path)


_filter_options = [
    click.option("--min-rating", type=float, default=None, help="Drop products rated below this."),
    click.option("--min-sold", type=int, default=None, help="Drop products sold fewer times."),
    click.option("--min-price", type=int, default=None, help="VND."),
    click.option("--max-price", type=int, default=None, help="VND."),
    click.option("--mall", "mall_only", is_flag=True, help="Shopee Mall shops only."),
    click.option("--save", "save_path", default=None, metavar="FILE",
                 help="Write the products to FILE for `catalog add --from`."),
]


def _with_filters(fn):
    for opt in reversed(_filter_options):
        fn = opt(fn)
    return fn


# ---------------------------------------------------------------------------
# Root group
# ---------------------------------------------------------------------------

@click.group(invoke_without_command=True)
@click.option("--json", "use_json", is_flag=True, help="Emit machine-readable JSON output.")
@click.version_option(VERSION, prog_name="cli-anything-shopee")
@click.pass_context
def cli(ctx: click.Context, use_json: bool) -> None:
    """Shopee product data + affiliate links for your own site."""
    global _json_output
    _json_output = use_json
    if ctx.invoked_subcommand is None:
        ctx.invoke(repl)


@cli.command("status")
@_handle_errors
def status_cmd() -> None:
    """Check Open API credentials and access (1 tiny API call)."""
    result = api.check_connectivity()
    _out(result)
    if not result.get("ok"):
        sys.exit(1)


@cli.command("search")
@click.argument("keyword")
@click.option("--sort", type=click.Choice(list(api.SORT_TYPES)), default="relevance", show_default=True)
@click.option("--limit", "-n", type=click.IntRange(1, 50), default=10, show_default=True)
@click.option("--page", type=int, default=1, show_default=True)
@_with_filters
@_handle_errors
def search_cmd(keyword, sort, limit, page, min_rating, min_sold, min_price, max_price,
               mall_only, save_path) -> None:
    """Search affiliate product offers by KEYWORD (Open API)."""
    res = api.product_offers(keyword, sort=sort, page=page, limit=limit)
    products = [from_api_node(n) for n in res.get("nodes") or []]
    products = filter_products(products, min_rating=min_rating, min_sold=min_sold,
                               min_price=min_price, max_price=max_price, mall_only=mall_only)
    meta = {"keyword": keyword, "sort": sort, "page": page,
            "has_next_page": (res.get("pageInfo") or {}).get("hasNextPage")}
    if save_path:
        _save_products(save_path, products, meta)
        meta["saved_to"] = save_path
    _out({**meta, "products": products})


@cli.command("item")
@click.argument("target")
@click.option("--shop-id", type=int, default=None, help="Needed when TARGET is a bare item id.")
@_handle_errors
def item_cmd(target: str, shop_id: int | None) -> None:
    """Look up one product by URL or item id (Open API): price, rating, link."""
    if target.isdigit():
        item_id = int(target)
    else:
        ids = parse_product_url(target)
        if ids["short"]:
            raise ValueError("Short links hide the item id. Open it once and pass the full URL.")
        item_id, shop_id = ids["item_id"], ids["shop_id"]
    res = api.product_offers(None, item_id=item_id, shop_id=shop_id, limit=1)
    nodes = res.get("nodes") or []
    if not nodes:
        _out({"ok": False, "item_id": item_id, "message": "Not found or not an affiliate offer (removed / out of program)"})
        sys.exit(1)
    _out({"products": [from_api_node(nodes[0])]})


@cli.command("link")
@click.argument("url")
@click.option("--sub-id", "sub_ids", multiple=True, help="Tracking sub id (up to 5), e.g. web, tet2027.")
@_handle_errors
def link_cmd(url: str, sub_ids: tuple[str, ...]) -> None:
    """Create an affiliate short link for any Shopee URL (Open API)."""
    host = urlparse(url).netloc.lower()
    if "shopee" not in host and not host.endswith("shp.ee"):
        raise ValueError(f"Not a Shopee URL: {url}")
    _out({"origin_url": url, "short_link": api.short_link(url, list(sub_ids))})


@cli.command("parse-url")
@click.argument("url")
@_handle_errors
def parse_url_cmd(url: str) -> None:
    """Extract shop id / item id from a Shopee product URL (offline)."""
    _out(parse_product_url(url))


# ---------------------------------------------------------------------------
# capture
# ---------------------------------------------------------------------------

@cli.group("capture")
def capture_group() -> None:
    """Read products from a page open in your own browser (no API needed)."""


@capture_group.command("script")
def capture_script() -> None:
    """Print the read-only JS snippet to run in the affiliate/shopee tab."""
    if _json_output:
        _out({"script": capture_core.CAPTURE_JS})
    else:
        click.echo(capture_core.CAPTURE_JS)


@capture_group.command("import")
@click.argument("path", type=click.Path(exists=True, dir_okay=False))
@_with_filters
@_handle_errors
def capture_import(path, min_rating, min_sold, min_price, max_price, mall_only, save_path) -> None:
    """Normalise a capture JSON file; optionally filter and --save it."""
    products = capture_core.load_capture(path)
    products = filter_products(products, min_rating=min_rating, min_sold=min_sold,
                               min_price=min_price, max_price=max_price, mall_only=mall_only)
    meta = {"source_file": path, "count": len(products)}
    if save_path:
        _save_products(save_path, products, meta)
        meta["saved_to"] = save_path
    _out({**meta, "products": products})


# ---------------------------------------------------------------------------
# catalog
# ---------------------------------------------------------------------------

@cli.group("catalog")
def catalog_group() -> None:
    """Read and update your site's JSON catalog (categories[].products[])."""


@catalog_group.command("list")
@click.argument("catalog_path", type=click.Path(exists=True, dir_okay=False))
@_handle_errors
def catalog_list(catalog_path: str) -> None:
    """List categories with product counts and search keywords."""
    _out(catalog_core.list_categories(catalog_core.load(catalog_path)))


def _parse_pick(pick: str | None, n: int) -> list[int]:
    if not pick:
        return list(range(n))
    idx = []
    for part in pick.split(","):
        part = part.strip()
        if "-" in part:
            a, b = part.split("-", 1)
            idx.extend(range(int(a) - 1, int(b)))
        elif part:
            idx.append(int(part) - 1)
    bad = [i + 1 for i in idx if i < 0 or i >= n]
    if bad:
        raise ValueError(f"--pick out of range (1..{n}): {bad}")
    return idx


@catalog_group.command("add")
@click.argument("catalog_path", type=click.Path(exists=True, dir_okay=False))
@click.argument("category")
@click.option("--from", "from_path", required=True, type=click.Path(exists=True, dir_okay=False),
              help="Products file from `search --save` or `capture import --save`.")
@click.option("--pick", default=None, help="1-based indexes, e.g. 1,3,5-7. Default: all.")
@click.option("--checked", default=None, help="price_checked date (YYYY-MM-DD). Default: today.")
@click.option("--allow-no-link", is_flag=True, help="Accept products without an affiliate link.")
@click.option("--dry-run", is_flag=True, help="Show the change without writing.")
@_handle_errors
def catalog_add(catalog_path, category, from_path, pick, checked, allow_no_link, dry_run) -> None:
    """Add/update products in CATEGORY (dedupe by item id, then name)."""
    products = _load_products(from_path)
    chosen = [products[i] for i in _parse_pick(pick, len(products))]
    data = catalog_core.load(catalog_path)
    report = catalog_core.add_products(data, category, chosen, checked=checked,
                                       require_affiliate=not allow_no_link)
    if not dry_run:
        catalog_core.save(catalog_path, data)
    report["written"] = not dry_run
    _out(report)


@catalog_group.command("stale")
@click.argument("catalog_path", type=click.Path(exists=True, dir_okay=False))
@click.option("--days", type=int, default=14, show_default=True)
@_handle_errors
def catalog_stale(catalog_path: str, days: int) -> None:
    """List products whose price was checked more than DAYS ago, and empty categories."""
    data = catalog_core.load(catalog_path)
    _out({"stale": catalog_core.stale_products(data, days),
          "empty_categories": catalog_core.empty_categories(data)})


@catalog_group.command("remove")
@click.argument("catalog_path", type=click.Path(exists=True, dir_okay=False))
@click.argument("category")
@click.argument("match")
@_handle_errors
def catalog_remove(catalog_path: str, category: str, match: str) -> None:
    """Remove products in CATEGORY whose name contains MATCH (or item id == MATCH)."""
    data = catalog_core.load(catalog_path)
    removed = catalog_core.remove_product(data, category, match)
    if removed:
        catalog_core.save(catalog_path, data)
    _out({"category": category, "removed": removed})


@catalog_group.command("refresh")
@click.argument("catalog_path", type=click.Path(exists=True, dir_okay=False))
@click.option("--dry-run", is_flag=True)
@_handle_errors
def catalog_refresh(catalog_path: str, dry_run: bool) -> None:
    """Re-check price/rating/sold of products that have item_id (Open API).

    Products no longer returned by the API are reported as `missing` (not deleted).
    """
    data = catalog_core.load(catalog_path)
    today = date.today().isoformat()
    changed, missing, skipped = [], [], 0
    for c in data["categories"]:
        for p in c.get("products") or []:
            if not p.get("item_id"):
                skipped += 1
                continue
            nodes = api.product_offers(None, item_id=p["item_id"], shop_id=p.get("shop_id"),
                                       limit=1).get("nodes") or []
            if not nodes:
                missing.append({"category": c.get("id"), "name": p.get("name")})
                continue
            fresh = from_api_node(nodes[0])
            if fresh["price"] != p.get("price"):
                changed.append({"category": c.get("id"), "name": p.get("name"),
                                "old_price": p.get("price"), "price": fresh["price"]})
            for f in ("price", "rating", "sold"):
                if fresh.get(f) is not None:
                    p[f] = fresh[f]
            p["price_checked"] = today
    if not dry_run:
        catalog_core.save(catalog_path, data)
    _out({"price_changed": changed, "missing": missing,
          "skipped_without_item_id": skipped, "written": not dry_run})


# ---------------------------------------------------------------------------
# REPL
# ---------------------------------------------------------------------------

@cli.command("repl")
def repl() -> None:
    """Interactive REPL (default when no subcommand is given)."""
    import shlex

    from cli_anything.shopee.utils.repl_skin import ReplSkin

    skin = ReplSkin(software="shopee", version=VERSION)
    skin.print_banner()
    pt_session = skin.create_prompt_session()
    while True:
        try:
            line = skin.get_input(pt_session).strip()
        except (KeyboardInterrupt, EOFError):
            skin.print_goodbye()
            break
        if not line:
            continue
        if line.lower() in ("exit", "quit", "q"):
            skin.print_goodbye()
            break
        try:
            cli.main(args=shlex.split(line), standalone_mode=False)
        except SystemExit:
            pass
        except Exception as exc:  # noqa: BLE001
            skin.error(str(exc))


def main() -> None:
    cli()


if __name__ == "__main__":
    main()
