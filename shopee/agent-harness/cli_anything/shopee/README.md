# cli-anything-shopee

Agent-native CLI for **Shopee affiliate marketers**: find products that pay
commission, create affiliate short links, and keep your own website's product
catalog (prices, ratings, links) up to date.

## Two data sources

| Source | Needs | Gives |
|---|---|---|
| **Shopee Affiliate Open API** (`search`, `item`, `link`, `catalog refresh`) | AppID + secret granted by Shopee at `affiliate.shopee.<tld>/open_api` | product offers with commission rate and a ready affiliate link (`offerLink`), short links with sub ids |
| **Browser capture** (`capture script`, `capture import`) | your own logged-in browser tab | whatever the page already shows: name, price, sold, rating, commission, image |

The capture snippet is read-only: no requests, no clicks. If Shopee shows a
verification page, solve it yourself and re-run; the tool never bypasses it.

## Install

```bash
pip install -e shopee/agent-harness
export SHOPEE_AFFILIATE_APP_ID=...      # optional, only for Open API commands
export SHOPEE_AFFILIATE_SECRET=...
export SHOPEE_AFFILIATE_REGION=vn       # vn (default) th my ph sg id tw br
```

## Typical affiliate workflow

```bash
# 1. find products that sell well and pay commission
cli-anything-shopee search "nến thơm" --sort commission --min-rating 4.7 --min-sold 500 --mall --save nen.json
# 2. put chosen ones into your site's catalog (dedupes by item id / name)
cli-anything-shopee catalog add site/data/gifts.json nen-thom --from nen.json --pick 1,2,4
# 3. weekly: refresh prices, find stale or empty sections
cli-anything-shopee catalog refresh site/data/gifts.json
cli-anything-shopee catalog stale site/data/gifts.json --days 14
# any Shopee URL -> tracked short link (sub ids show up in your conversion report)
cli-anything-shopee link "https://shopee.vn/product/123/456" --sub-id website --sub-id tet2027
```

Without Open API access, replace step 1 with:

```bash
cli-anything-shopee capture script > capture.js   # run in the affiliate.shopee.vn product offer tab
cli-anything-shopee capture import captured.json --min-rating 4.7 --save nen.json
```
then create the links with the portal's "Lấy link" button and paste them into
`affiliate_url` in `nen.json` before `catalog add`.

Add `--json` before any command for machine-readable output. Run with no
arguments for the REPL.

## Catalog format

```json
{"categories": [{"id": "nen-thom", "products": [
  {"name": "...", "price": 199000, "image": "...", "shop": "...", "rating": 4.9,
   "sold": 1520, "affiliate_url": "https://s.shopee.vn/...", "price_checked": "2026-12-20",
   "item_id": 67890, "shop_id": 12345}
]}]}
```
Other keys (category text, `why`, `tips` ...) are preserved. A `.bak` copy is
written before every change.
