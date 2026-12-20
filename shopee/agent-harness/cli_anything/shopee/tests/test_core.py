"""Unit tests for cli-anything-shopee (no network)."""

from __future__ import annotations

import hashlib
import json
from datetime import date

import pytest

from cli_anything.shopee.core import catalog
from cli_anything.shopee.core.capture import CAPTURE_JS, load_capture
from cli_anything.shopee.core.products import (
    filter_products, from_api_node, from_capture, parse_count, parse_product_url,
    parse_vnd, to_gift_product,
)
from cli_anything.shopee.utils import shopee_backend as api


# --- signature -------------------------------------------------------------

def test_sign_matches_formula():
    expected = hashlib.sha256(b"123" + b"1577836800" + b'{"query":"{a}"}' + b"sec").hexdigest()
    assert api.sign("123", 1577836800, '{"query":"{a}"}', "sec") == expected


def test_build_request_signs_exact_body():
    body, headers = api.build_request("{x}", app_id="42", secret="s", timestamp=100)
    assert body == b'{"query":"{x}"}'
    sig = api.sign("42", 100, body.decode(), "s")
    assert headers["Authorization"] == f"SHA256 Credential=42, Timestamp=100, Signature={sig}"


def test_build_request_keeps_unicode_in_signed_payload():
    body, headers = api.build_request('{q(keyword:"nến thơm")}', app_id="1", secret="s", timestamp=1)
    assert "nến thơm" in body.decode("utf-8")
    assert api.sign("1", 1, body.decode("utf-8"), "s") in headers["Authorization"]


def test_missing_credentials(monkeypatch):
    monkeypatch.delenv("SHOPEE_AFFILIATE_APP_ID", raising=False)
    monkeypatch.delenv("SHOPEE_AFFILIATE_SECRET", raising=False)
    with pytest.raises(api.ShopeeAPIError, match="capture script"):
        api.get_credentials()


def test_endpoint_region(monkeypatch):
    monkeypatch.delenv("SHOPEE_AFFILIATE_ENDPOINT", raising=False)
    monkeypatch.setenv("SHOPEE_AFFILIATE_REGION", "th")
    assert api.get_endpoint() == "https://open-api.affiliate.shopee.co.th/graphql"
    monkeypatch.setenv("SHOPEE_AFFILIATE_REGION", "xx")
    with pytest.raises(api.ShopeeAPIError):
        api.get_endpoint()


# --- url / number parsing --------------------------------------------------

@pytest.mark.parametrize("url,shop,item", [
    ("https://shopee.vn/Nen-thom-i.12345.67890?sp_atk=x", 12345, 67890),
    ("https://shopee.vn/product/111/222", 111, 222),
    ("https://shopee.vn/myshop/333/444", 333, 444),
])
def test_parse_product_url(url, shop, item):
    r = parse_product_url(url)
    assert (r["shop_id"], r["item_id"], r["short"]) == (shop, item, False)
    assert r["url"] == f"https://shopee.vn/product/{shop}/{item}"


def test_parse_short_link_and_errors():
    assert parse_product_url("https://s.shopee.vn/AbCd")["short"] is True
    assert parse_product_url("https://shp.ee/xyz")["short"] is True
    with pytest.raises(ValueError):
        parse_product_url("https://example.com/-i.1.2")
    with pytest.raises(ValueError):
        parse_product_url("https://shopee.vn/search?keyword=a")


@pytest.mark.parametrize("raw,val", [
    ("₫199.000", 199000), ("199,000", 199000), ("199000.00", 199000), (199000, 199000),
    ("1,2tr", 1200000), ("350k", 350000), ("", None), (None, None), ("₫ 1.250.000", 1250000),
])
def test_parse_vnd(raw, val):
    assert parse_vnd(raw) == val


@pytest.mark.parametrize("raw,val", [
    ("Đã bán 1,2k", 1200), ("10k+", 10000), ("3.5tr", 3500000), (1234, 1234),
    ("Đã bán 1.234", 1234), ("", None), ("abc", None),
])
def test_parse_count(raw, val):
    assert parse_count(raw) == val


# --- normalisation -----------------------------------------------------------

API_NODE = {
    "itemId": 67890, "shopId": 12345, "productName": " Nến thơm hoa hồng ",
    "priceMin": "199000.00", "priceMax": "259000.00", "sales": 1520, "ratingStar": "4.9",
    "imageUrl": "https://cf.shopee.vn/file/abc", "shopName": "Candle Mall", "shopType": [1],
    "productLink": "https://shopee.vn/product/12345/67890", "offerLink": "https://s.shopee.vn/XyZ",
    "commissionRate": "0.08",
}


def test_from_api_node():
    p = from_api_node(API_NODE)
    assert p["name"] == "Nến thơm hoa hồng"
    assert p["price"] == 199000 and p["price_max"] == 259000
    assert p["rating"] == 4.9 and p["sold"] == 1520
    assert p["shop_type"] == "mall" and p["commission_rate"] == 0.08
    assert p["affiliate_url"] == "https://s.shopee.vn/XyZ"


def test_from_capture():
    p = from_capture({"name": "Son kem", "price": "₫189.000", "sold": "Đã bán 2,3k",
                      "commission": "7,5", "rating": "4.8",
                      "image": "https://down-vn.img.susercontent.com/file/x?resize=1",
                      "url": "https://shopee.vn/Son-i.1.2"})
    assert p["price"] == 189000 and p["sold"] == 2300 and p["commission_rate"] == 0.075
    assert p["image"].endswith("/file/x") and p["item_id"] == 2


def test_to_gift_product_and_filter():
    p = from_api_node(API_NODE)
    g = to_gift_product(p, "2026-12-20")
    assert set(g) >= {"name", "price", "image", "shop", "rating", "sold", "affiliate_url", "price_checked"}
    assert g["item_id"] == 67890 and g["price_checked"] == "2026-12-20"
    assert filter_products([p], min_rating=4.95) == []
    assert filter_products([p], mall_only=True, max_price=200000) == [p]


def test_capture_js_is_read_only():
    for forbidden in ("fetch(", "XMLHttpRequest", ".click(", "captcha"):
        assert forbidden not in CAPTURE_JS
    assert "Lấy link" in CAPTURE_JS


def test_load_capture_accepts_string_and_list(tmp_path):
    recs = [{"name": "A", "price": "₫10.000"}, {"name": "", "price": "1"}]
    f = tmp_path / "c.json"
    f.write_text(json.dumps(json.dumps(recs)), encoding="utf-8")
    out = load_capture(f)
    assert len(out) == 1 and out[0]["price"] == 10000


# --- catalog -----------------------------------------------------------------

def _catalog():
    return {"meta": {"x": 1}, "categories": [
        {"id": "nen", "name": "Nến", "products": [
            {"name": "Nến cũ", "price": 100000, "affiliate_url": "https://s.shopee.vn/a",
             "price_checked": "2026-11-01", "why": "keep me"}]},
        {"id": "son", "name": "Son", "products": []},
    ]}


def test_add_products_add_update_skip():
    data = _catalog()
    new = from_api_node(API_NODE)
    upd = {"name": "nến  CŨ", "price": 90000, "affiliate_url": "https://s.shopee.vn/a"}
    nolink = {**from_api_node(API_NODE), "item_id": 1, "name": "No link", "affiliate_url": ""}
    rep = catalog.add_products(data, "nen", [new, upd, nolink], checked="2026-12-20")
    assert [a["name"] for a in rep["added"]] == ["Nến thơm hoa hồng"]
    assert rep["updated"][0]["old_price"] == 100000
    assert rep["skipped"][0]["reason"] == "no affiliate_url"
    prods = data["categories"][0]["products"]
    assert prods[0]["price"] == 90000 and prods[0]["why"] == "keep me"
    # same item id again -> update, not duplicate
    rep2 = catalog.add_products(data, "nen", [new])
    assert rep2["added"] == [] and len(prods) == 2


def test_find_category_error():
    with pytest.raises(KeyError, match="nen, son"):
        catalog.find_category(_catalog(), "zzz")


def test_stale_and_empty():
    data = _catalog()
    assert catalog.stale_products(data, 14, today=date(2026, 12, 20))[0]["name"] == "Nến cũ"
    assert catalog.stale_products(data, 60, today=date(2026, 12, 20)) == []
    assert catalog.empty_categories(data) == ["son"]


def test_remove_and_save_roundtrip(tmp_path):
    data = _catalog()
    assert catalog.remove_product(data, "nen", "cũ") == ["Nến cũ"]
    f = tmp_path / "gifts.json"
    f.write_text("{}", encoding="utf-8")
    catalog.save(f, data)
    assert (tmp_path / "gifts.json.bak").read_text() == "{}"
    assert catalog.load(f)["meta"] == {"x": 1}
    with pytest.raises(ValueError):
        catalog.load(tmp_path / "gifts.json.bak")
