"""End-to-end tests for cli-anything-shopee.

* A local fake GraphQL server checks that the real CLI subprocess sends a
  correctly signed request and handles both success and Shopee error codes.
* `TestRealOpenAPI` hits the real Shopee Affiliate Open API and is skipped
  unless SHOPEE_AFFILIATE_APP_ID and SHOPEE_AFFILIATE_SECRET are set.
"""

from __future__ import annotations

import json
import os
import re
import subprocess
import sys
import threading
from http.server import BaseHTTPRequestHandler, HTTPServer
from pathlib import Path

import pytest

from cli_anything.shopee.utils.shopee_backend import sign

APP_ID, SECRET = "999", "topsecret"

NODE = {
    "itemId": 67890, "shopId": 12345, "productName": "Nến thơm hoa hồng",
    "priceMin": "199000", "priceMax": "199000", "sales": 1520, "ratingStar": "4.9",
    "imageUrl": "https://cf.shopee.vn/file/abc", "shopName": "Candle Mall", "shopType": [1],
    "productLink": "https://shopee.vn/product/12345/67890", "offerLink": "https://s.shopee.vn/XyZ",
    "commissionRate": "0.08",
}


class _Handler(BaseHTTPRequestHandler):
    received: list[dict] = []
    mode = "ok"

    def log_message(self, *a):  # silence
        pass

    def do_POST(self):
        body = self.rfile.read(int(self.headers["Content-Length"])).decode("utf-8")
        auth = self.headers.get("Authorization", "")
        m = re.fullmatch(r"SHA256 Credential=(\w+), Timestamp=(\d+), Signature=([0-9a-f]{64})", auth)
        valid = bool(m) and m.group(3) == sign(m.group(1), int(m.group(2)), body, SECRET)
        type(self).received.append({"body": body, "valid": valid})
        query = json.loads(body)["query"]
        if not valid:
            out = {"errors": [{"message": "Invalid Signature", "extensions": {"code": 10020}}]}
        elif type(self).mode == "denied":
            out = {"errors": [{"message": "no access", "extensions": {"code": 10035}}]}
        elif "generateShortLink" in query:
            out = {"data": {"generateShortLink": {"shortLink": "https://s.shopee.vn/NEW"}}}
        else:
            out = {"data": {"productOfferV2": {"nodes": [NODE], "pageInfo": {"hasNextPage": False}}}}
        raw = json.dumps(out).encode()
        self.send_response(200)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(raw)))
        self.end_headers()
        self.wfile.write(raw)


@pytest.fixture()
def fake_api():
    _Handler.received = []
    _Handler.mode = "ok"
    srv = HTTPServer(("127.0.0.1", 0), _Handler)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    yield f"http://127.0.0.1:{srv.server_port}/graphql"
    srv.shutdown()


def run_cli(args, endpoint=None, creds=True):
    env = {k: v for k, v in os.environ.items() if not k.startswith("SHOPEE_AFFILIATE")}
    env["PYTHONIOENCODING"] = "utf-8"
    if creds:
        env.update(SHOPEE_AFFILIATE_APP_ID=APP_ID, SHOPEE_AFFILIATE_SECRET=SECRET)
    if endpoint:
        env["SHOPEE_AFFILIATE_ENDPOINT"] = endpoint
    return subprocess.run([sys.executable, "-m", "cli_anything.shopee", *args],
                          capture_output=True, text=True, env=env, timeout=60)


def test_search_signed_and_saved(fake_api, tmp_path):
    out = tmp_path / "p.json"
    r = run_cli(["--json", "search", "nến thơm", "--sort", "sales", "--mall", "--save", str(out)], fake_api)
    assert r.returncode == 0, r.stderr
    doc = json.loads(r.stdout)
    assert doc["products"][0]["affiliate_url"] == "https://s.shopee.vn/XyZ"
    assert _Handler.received[0]["valid"] is True
    assert 'keyword:\\"nến thơm\\"' in _Handler.received[0]["body"] or "nến thơm" in _Handler.received[0]["body"]
    assert "sortType:2" in _Handler.received[0]["body"]
    assert json.loads(out.read_text())["products"][0]["item_id"] == 67890


def test_item_and_link(fake_api):
    r = run_cli(["--json", "item", "https://shopee.vn/Nen-i.12345.67890"], fake_api)
    assert r.returncode == 0, r.stderr
    assert "itemId:67890" in _Handler.received[-1]["body"]
    r = run_cli(["--json", "link", "https://shopee.vn/product/12345/67890", "--sub-id", "web"], fake_api)
    assert json.loads(r.stdout)["short_link"] == "https://s.shopee.vn/NEW"
    assert 'subIds:[\\"web\\"]' in _Handler.received[-1]["body"]


def test_no_access_error_is_explained(fake_api):
    _Handler.mode = "denied"
    r = run_cli(["status"], fake_api)
    assert r.returncode == 1
    assert "10035" in r.stdout and "capture" in r.stdout


def test_missing_credentials_message():
    r = run_cli(["search", "x"], creds=False)
    assert r.returncode == 1 and "SHOPEE_AFFILIATE_APP_ID" in r.stderr


def test_capture_to_catalog_workflow(tmp_path):
    """Browser capture -> filter -> add to a site catalog -> stale report."""
    cap = tmp_path / "cap.json"
    cap.write_text(json.dumps([
        {"name": "Son kem lì", "price": "₫189.000", "sold": "Đã bán 2,3k", "rating": "4.8",
         "image": "https://down-vn.img.susercontent.com/file/x", "shop_type": "mall"},
        {"name": "Son rẻ", "price": "₫39.000", "rating": "4.1"},
    ], ensure_ascii=False), encoding="utf-8")
    prod = tmp_path / "prod.json"
    r = run_cli(["--json", "capture", "import", str(cap), "--min-rating", "4.5", "--save", str(prod)])
    assert r.returncode == 0, r.stderr
    saved = json.loads(prod.read_text())
    assert [p["name"] for p in saved["products"]] == ["Son kem lì"]
    # add an affiliate link the user created with "Lấy link"
    saved["products"][0]["affiliate_url"] = "https://s.shopee.vn/SON"
    prod.write_text(json.dumps(saved, ensure_ascii=False), encoding="utf-8")

    site = tmp_path / "gifts.json"
    site.write_text(json.dumps({"categories": [{"id": "son", "name": "Son", "products": []}]}), encoding="utf-8")
    r = run_cli(["--json", "catalog", "add", str(site), "son", "--from", str(prod), "--checked", "2026-01-01"])
    assert r.returncode == 0, r.stderr
    p = json.loads(site.read_text())["categories"][0]["products"][0]
    assert p == {"name": "Son kem lì", "price": 189000, "image": "https://down-vn.img.susercontent.com/file/x",
                 "shop": "", "rating": 4.8, "sold": 2300, "affiliate_url": "https://s.shopee.vn/SON",
                 "price_checked": "2026-01-01"}
    r = run_cli(["--json", "catalog", "stale", str(site), "--days", "30"])
    assert json.loads(r.stdout)["stale"][0]["name"] == "Son kem lì"
    r = run_cli(["catalog", "list", str(site)])
    assert "son" in r.stdout


def test_refresh_updates_price(fake_api, tmp_path):
    site = tmp_path / "gifts.json"
    site.write_text(json.dumps({"categories": [{"id": "nen", "products": [
        {"name": "Nến", "price": 250000, "item_id": 67890, "shop_id": 12345,
         "affiliate_url": "https://s.shopee.vn/a", "price_checked": "2026-01-01"},
        {"name": "No id", "price": 1, "affiliate_url": "x", "price_checked": "2026-01-01"}]}]}), encoding="utf-8")
    r = run_cli(["--json", "catalog", "refresh", str(site)], fake_api)
    assert r.returncode == 0, r.stderr
    rep = json.loads(r.stdout)
    assert rep["price_changed"][0]["price"] == 199000 and rep["skipped_without_item_id"] == 1
    assert json.loads(site.read_text())["categories"][0]["products"][0]["price"] == 199000


def test_capture_script_prints_js():
    r = run_cli(["capture", "script"])
    assert r.returncode == 0 and "__shopeeCapture" in r.stdout


@pytest.mark.skipif(not (os.environ.get("SHOPEE_AFFILIATE_APP_ID") and os.environ.get("SHOPEE_AFFILIATE_SECRET")),
                    reason="real Shopee Affiliate Open API credentials not set")
class TestRealOpenAPI:
    def test_real_search(self):
        r = subprocess.run([sys.executable, "-m", "cli_anything.shopee", "--json", "search", "nến thơm", "-n", "3"],
                           capture_output=True, text=True, timeout=60)
        assert r.returncode == 0, r.stderr
        products = json.loads(r.stdout)["products"]
        assert products and all(p["affiliate_url"] for p in products)
        print(f"\n  Real API returned {len(products)} products, first: {products[0]['name']}")
