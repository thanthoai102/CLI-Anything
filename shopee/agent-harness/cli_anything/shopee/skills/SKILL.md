---
name: "cli-anything-shopee"
description: >-
  Agent-native CLI for Shopee affiliate marketing: search commission-paying product offers,
  create tracked affiliate short links, and sync products into your own site's JSON catalog.
---

# Shopee Affiliate CLI Skill

## Identity
- **Name**: cli-anything-shopee
- **Version**: 1.0.0
- **Category**: commerce
- **Entry Point**: `cli-anything-shopee`

## What This CLI Does
Helps an affiliate publisher earn commission from Shopee: find products that sell well and
pay commission, turn any Shopee URL into a tracked affiliate short link, and keep a website's
product catalog (price, rating, sold, image, link) fresh.

Two sources:
- **Shopee Affiliate Open API** (official GraphQL). Needs AppID + secret that Shopee grants per
  affiliate account. Error `10035` = account not granted yet.
- **Browser capture**: a read-only JS snippet run in the user's own logged-in tab. It never
  sends requests or clicks. If Shopee shows a verification page, stop and let the user handle it.

## Prerequisites
- Python >= 3.10, `pip install -e shopee/agent-harness`
- Open API commands: `SHOPEE_AFFILIATE_APP_ID`, `SHOPEE_AFFILIATE_SECRET`,
  optional `SHOPEE_AFFILIATE_REGION` (vn default; th my ph sg id tw br)

## Command Reference
```bash
cli-anything-shopee status                                   # check credentials/access
cli-anything-shopee search "<keyword>" [--sort relevance|sales|price-asc|price-desc|commission]
    [-n 10] [--page 1] [--min-rating 4.7] [--min-sold 500] [--min-price N] [--max-price N]
    [--mall] [--save products.json]
cli-anything-shopee item <product-url|item-id> [--shop-id N]   # one product, current price
cli-anything-shopee link <shopee-url> [--sub-id web --sub-id tet2027]   # affiliate short link
cli-anything-shopee parse-url <shopee-url>                     # shop/item id, offline
cli-anything-shopee capture script                             # JS for the browser tab
cli-anything-shopee capture import captured.json [filters] [--save products.json]
cli-anything-shopee catalog list <catalog.json>
cli-anything-shopee catalog add <catalog.json> <category-id> --from products.json [--pick 1,3,5-7] [--dry-run]
cli-anything-shopee catalog stale <catalog.json> [--days 14]
cli-anything-shopee catalog refresh <catalog.json> [--dry-run] # Open API, by item_id
cli-anything-shopee catalog remove <catalog.json> <category-id> <name-part|item-id>
```
Put `--json` before the command for machine-readable output. No subcommand opens the REPL.

## Common Agent Patterns

### Fill a category with high-commission bestsellers (Open API)
```bash
cli-anything-shopee --json catalog list site/data/gifts.json        # read search_keywords
cli-anything-shopee --json search "nến thơm" --sort commission --min-rating 4.7 --min-sold 300 --mall --save /tmp/nen.json
cli-anything-shopee --json catalog add site/data/gifts.json nen-thom --from /tmp/nen.json --pick 1-4
```

### Without Open API access (browser capture)
1. `cli-anything-shopee --json capture script` and run the `script` in the user's
   affiliate.shopee.vn product-offer tab (slowly, one page at a time).
2. Save the returned JSON string to a file, then
   `cli-anything-shopee --json capture import file.json --min-rating 4.7 --save /tmp/p.json`.
3. For each chosen product create the link with the portal's "Lấy link" button (only the
   user's own account) and set `affiliate_url` in `/tmp/p.json`.
4. `catalog add ... --from /tmp/p.json`. Products without `affiliate_url` are skipped.

### Weekly maintenance
```bash
cli-anything-shopee --json catalog refresh site/data/gifts.json   # prices; reports missing items
cli-anything-shopee --json catalog stale site/data/gifts.json --days 14
```

## Notes
- Prices are integer VND; `commission_rate` 0.08 means 8 %.
- `catalog add` dedupes by `item_id`, then by name, and keeps hand-written fields.
- A `.bak` copy of the catalog is written before every change.
- Sub ids (max 5) appear in Shopee's conversion report: use them to see which page earns.
