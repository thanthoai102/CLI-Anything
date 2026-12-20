# SHOPEE — Architecture & Design

## Overview

`cli-anything-shopee` lets an agent do the day-to-day work of a Shopee affiliate
publisher: find product offers that sell and pay commission, create tracked affiliate
short links, and keep the publisher's own website catalog up to date.

## Backends

1. **Shopee Affiliate Open API** — GraphQL at `https://open-api.affiliate.shopee.<tld>/graphql`.
   Auth header `SHA256 Credential=<AppId>, Timestamp=<unix>, Signature=<hex>` where
   `Signature = SHA256(AppId + Timestamp + Payload + Secret)` and Payload is the exact
   request body. Implemented with the standard library in `utils/shopee_backend.py`.
   Used queries: `productOfferV2` (keyword / itemId / shopId, sortType, page, limit) and
   `generateShortLink(input:{originUrl, subIds})`. Access is granted per account by
   Shopee; error `10035` means not granted yet.
2. **Browser capture** — `core/capture.py` ships a read-only JS snippet that reads the
   product cards already rendered in the user's own logged-in tab (affiliate portal product
   offer list or shopee.vn listings). No requests, no clicks, never touches verification
   pages. Its JSON output is normalised by `capture import`.

## Data model

All sources normalise to one product dict (`core/products.py`): item_id, shop_id, name,
price (int VND), price_max, image, shop, shop_type, rating, sold, commission_rate (0.08 = 8 %),
url, affiliate_url, source.

The sink is a site catalog JSON with `categories[].products[]` (`core/catalog.py`).
Writes are atomic and keep a `.bak` of the previous file. Hand-written keys are preserved.

## Command Hierarchy

```
cli-anything-shopee [--json]
├── status                         Open API credential/access check
├── search <keyword>               productOfferV2 + filters, --save
├── item <url|item-id>             one product's current offer
├── link <url> [--sub-id ...]      generateShortLink
├── parse-url <url>                shop/item id (offline)
├── capture script | import <file> browser capture
└── catalog list | add | stale | refresh | remove
```

## Testing

- `test_core.py`: signature, parsing, normalisation, catalog logic (no network).
- `test_full_e2e.py`: drives the installed CLI as a subprocess against a local fake
  GraphQL server that verifies every signature; a real Open API test runs when
  `SHOPEE_AFFILIATE_APP_ID` / `SHOPEE_AFFILIATE_SECRET` are set.
