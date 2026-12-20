# cli-anything-shopee test plan

## Inventory
- `test_core.py`: ~34 unit tests (signature, URL/number parsing, normalisation, catalog ops). No network.
- `test_full_e2e.py`: 8 tests. A local fake GraphQL server verifies the CLI subprocess sends
  correctly signed requests (`SHA256(AppId+Timestamp+Payload+Secret)`), plus a real Open API
  test that runs only when `SHOPEE_AFFILIATE_APP_ID` / `SHOPEE_AFFILIATE_SECRET` are set.

## Unit plan
- `shopee_backend`: signature formula, exact signed body (incl. Vietnamese text), auth header,
  missing credentials message, region endpoints.
- `products`: `-i.<shop>.<item>`, `/product/<shop>/<item>`, `/<shop>/<shop>/<item>`, short links,
  non-Shopee URLs; VND strings (`₫199.000`, `199000.00`, `1,2tr`, `350k`); counts (`Đã bán 1,2k`);
  API node and capture record normalisation; filters.
- `capture`: snippet is read-only (no fetch/XHR/click), capture file shapes.
- `catalog`: add / update-in-place (keeps hand-written fields) / skip without affiliate link,
  dedupe by item id, stale + empty reports, remove, atomic save with `.bak`.

## Workflows
1. **API research -> save** (`search --sort sales --mall --save`): verified signature, sortType, saved file.
2. **Item lookup + short link with sub id**: verified itemId and subIds in the request.
3. **No Open API access**: error 10035 explained with the capture fallback.
4. **Browser capture -> catalog**: import, filter by rating, add with link, stale report.
5. **Catalog refresh**: price change detected and written, products without item id skipped.

## Results
```
41 passed, 1 skipped (real Open API: no credentials in CI)
```
