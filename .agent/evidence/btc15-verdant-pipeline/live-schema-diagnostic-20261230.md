# Live HTTP 200 Schema Diagnostic — 2026-12-30 (Priority 1)

Read-only sanitized schema inspection against live Kalshi endpoints from the pinned Stage 1 release (`stage1-f33d639`). Zero credentials, auth headers, or raw keys recorded.

## Finding 1 — REST `/trade-api/v2/markets?series_ticker=KXBTC15M&status=open`

- Returns **no `quote_time` field**.
- Only timestamp fields returned: `created_time`, `open_time`, `close_time`, `expected_expiration_time`, `latest_expiration_time`, `occurrence_datetime`, `updated_time` (slot-open metadata update time, **not** live quote observation time).
- Price structure: `price_level_structure: "tapered_deci_cent"` (`0.0010` ticks in `[0.00, 0.10)` and `[0.90, 1.00]`; `0.0100` in `[0.10, 0.90]`), with `yes_bid_dollars`, `yes_ask_dollars`, `no_bid_dollars`, `no_ask_dollars`, `yes_bid_size_fp`, `yes_ask_size_fp`.
- **Implication:** REST polling `/markets` can never establish real-time `quote_time` provenance. Live WebSocket v2 (`orderbook_delta` + `ticker`, **Stage 4**) is required for verified quote timestamps and PR #79's 1-second fillability check.

## Finding 2 — Signed `/trade-api/v2/cfbenchmarks/values?id=BRTI`

- Authenticated signed GET returns `HTTP 200 OK` with **3,600 fresh 1-second samples** (`data.serverTime` within ~0.4s of wall clock; newest sample ~1.1s old):
  ```json
  {
    "data": {
      "serverTime": "2026-12-31T00:15:52.763Z",
      "payload": [{"value": "49775.39", "time": 1798672553000}, "... len=3600"]
    }
  }
  ```
- **Root cause of `invalid_brti_observation`:** Kalshi does **not** echo `"id": "BRTI"` or `"instrument": "BRTI"` inside `data`, `data.payload`, or each row. `kxbtc15m_index_provider.signed_brti()` (lines 92–95) requires an echoed `id`/`instrument` field, so it has been silently rejecting 100% of live signed BRTI responses and falling back to `exchange_spot_proxy`.
- **Recommended follow-up fix (separate tiny PR):** Pass `request_id="BRTI"` from `KalshiClient.fetch_cf_brti_observation()` into `signed_brti(data, received, request_id="BRTI")`, still strictly rejecting any response that echoes a conflicting `id`/`instrument`/`index_id`/`symbol` or fails freshness/monotonic checks.

## Prioritization Order

1. **Done:** Live HTTP 200 schema diagnostic (this document).
2. **Now (Stage 3, #84):** Local UTC-partitioned append-only spool + hash-verified SSD archival (eliminates the flat exFAT directory bottleneck, 1-second filename collisions, and per-process sequence resets).
3. **Next:** Tiny `signed_brti(..., request_id="BRTI")` fix PR + **Stage 4** (Kalshi WebSocket v2 sequenced `orderbook_delta` + `orderbook_snapshot` recorder modeled on `ryanfrigo/kalshi-ai-trading-bot`'s `kalshi_ws.py`).
