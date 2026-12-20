"""capture.py — read product cards from a page the user already has open.

Used when the account has no Open API access. The snippet only reads what is
already rendered in the user's own logged-in browser tab (for example
https://affiliate.shopee.vn/offer/product_offer). It makes no requests, does
not click anything and does not touch Shopee's verification pages: if Shopee
shows a verify/CAPTCHA page, the user handles it and re-runs the snippet.

Flow:
  1. cli-anything-shopee capture script            -> prints the JS snippet
  2. run it in the tab (DevTools console, or an agent's browser tool)
  3. save the JSON it returns to a file
  4. cli-anything-shopee capture import file.json  -> normalised products
"""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

from cli_anything.shopee.core.products import from_capture

CAPTURE_JS = r"""
(() => {
  // Reads visible product cards on affiliate.shopee.vn / shopee.vn. Read-only.
  const LINK_RE = /(-i\.\d+\.\d+|\/product\/\d+\/\d+)/;
  const isImg = (img) => /susercontent|cf\.shopee/.test(img.src || '') && !/label_xtra|icon/i.test(img.src);
  const cards = new Set();
  // 1) affiliate dashboard: walk up from each "Lấy link" / "Get link" button
  document.querySelectorAll('button, a, span, div').forEach((el) => {
    const t = (el.innerText || '').trim();
    if (!/^(Lấy link|Get link)$/i.test(t)) return;
    let n = el;
    for (let i = 0; i < 10 && n; i++, n = n.parentElement) {
      if ([...n.querySelectorAll('img')].some(isImg) && /₫/.test(n.innerText || '')) { cards.add(n); break; }
    }
  });
  // 2) shopee.vn search/shop pages: anchors that point at a product
  if (!cards.size) {
    document.querySelectorAll('a[href]').forEach((a) => {
      if (LINK_RE.test(a.getAttribute('href')) && /₫/.test(a.innerText || '')) cards.add(a);
    });
  }
  const out = [];
  cards.forEach((c) => {
    const text = c.innerText || '';
    const lines = [];
    const tw = document.createTreeWalker(c, NodeFilter.SHOW_TEXT);
    for (let t = tw.nextNode(); t; t = tw.nextNode()) { const v = t.nodeValue.trim(); if (v) lines.push(v); }
    const img = [...c.querySelectorAll('img')].find(isImg);
    const a = c.matches('a[href]') ? c : [...c.querySelectorAll('a[href]')].find((x) => LINK_RE.test(x.getAttribute('href')));
    const price = (text.match(/₫\s?([\d.,]+)/) || text.match(/([\d.,]+)\s?₫/) || [])[1] || '';
    const sold = (text.match(/(?:Đã bán|Sold)\s*([\d.,]+\s*(?:k|tr|m)?\+?)/i) || [])[1] || '';
    const comm = (text.match(/(?:Hoa hồng|Commission)[^\d]{0,20}([\d.,]+)\s*%/i) || text.match(/([\d.,]+)\s*%/) || [])[1] || '';
    const rating = (text.match(/(?:^|\s)([1-5][.,]\d)(?:\s|$)/m) || [])[1] || '';
    const name = (img && img.alt && img.alt.length > 8) ? img.alt
      : (lines.filter((l) => !/₫|%|Đã bán|Sold|Lấy link|Get link|Hoa hồng|Commission|^Mall$|^[\d.,]+[k+]*$/i.test(l)).sort((x, y) => y.length - x.length)[0] || '');
    out.push({
      name, price, sold, commission: comm, rating,
      image: img ? img.src.split('?')[0] : '',
      url: a ? new URL(a.getAttribute('href'), location.href).href : '',
      shop_type: /Mall/.test(text) ? 'mall' : '',
      page: location.href,
    });
  });
  const prev = window.__shopeeCapture || [];
  const seen = new Set(prev.map((p) => p.name + '|' + p.price));
  out.forEach((p) => { if (!seen.has(p.name + '|' + p.price)) { prev.push(p); seen.add(p.name + '|' + p.price); } });
  window.__shopeeCapture = prev;
  return JSON.stringify(prev);
})();
""".strip()


def load_capture(path: str | Path) -> list[dict[str, Any]]:
    """Load a capture JSON file (list of records, or {"products": [...]})."""
    raw = json.loads(Path(path).read_text(encoding="utf-8"))
    if isinstance(raw, str):  # snippet output saved with surrounding quotes
        raw = json.loads(raw)
    if isinstance(raw, dict):
        raw = raw.get("products") or raw.get("nodes") or []
    if not isinstance(raw, list):
        raise ValueError("Capture file must contain a JSON list of products")
    out = [from_capture(r) for r in raw if isinstance(r, dict)]
    return [p for p in out if p["name"] and p["price"]]
