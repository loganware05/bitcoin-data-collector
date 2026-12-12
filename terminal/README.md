# BTC / 15 — KXBTC15M Paper Decision Terminal

A desktop-first, permanently **paper-only** visual trading terminal and evidence auditor for monitoring a single Kalshi `KXBTC15M` 15-minute Bitcoin market. Designed as a second-opinion companion to the Python monitor/decision engine (`loganware05/bitcoin-data-collector`), with deterministic demo scenarios, zero-look-ahead local replay, versioned JSON evidence exports, and an optional server-side read-only bridge adapter.

No order placement, wallet, deposit, broker action, autonomous trading agent, or LLM forecast generation exists anywhere in this application.

---

## Local Commands

```bash
npm install
npm run dev      # Starts Express + Vite dev server on http://localhost:3000
npm run lint     # Runs TypeScript type checking (tsc --noEmit)
npm run build    # Builds production frontend bundle into dist/
npm test         # Runs node:test automated test suite via tsx
```

---

## Modes & Credentials

1. **Demo Mode (Default — Zero Credentials Required)**
   - Uses a deterministic seeded PRNG (`mulberry32`) and a simulated clock starting at the canonical fixture (`2026-12-09T14:08:18Z`, `KXBTC15M-DEMO-001`, `06:42` remaining, `+$52.18` distance driven by settlement reference, `61%` model UP vs `58%` YES midpoint, `+3 pp`, `0¢` YES net edge, `NO TRADE`).
   - Includes 45 minutes of warm-up 1m OHLCV candles, 3 consecutive 15-minute windows (`DEMO-001`, `DEMO-002`, `DEMO-003`), plus an unpopulated 4th window to verify `"Awaiting next market."` rollover behavior.
   - Named scenarios: `NO TRADE (Fixture)`, `Illustrative YES`, `Illustrative NO`, `Stale feed`, `Missing ref`, and `Rollover`.
   - Always displays a persistent `DEMO` badge alongside `PAPER ONLY`.

2. **Replay & Local Import (Zero Credentials Required)**
   - Accepts a single raw decision JSON object, a JSON array of reports, JSONL/NDJSON of timestamped monitor reports, a `btc15.bundle.v1` bundle, or a previously exported `btc15.window_export.v1` file.
   - Sample downloadable bundle: `/sample-kxbtc15m-bundle.json` (accessible via the **Example bundle** button in Replay view).
   - Validates file extension, 5 MB size cap, and row schema; rejects `approved_for_execution=true`; reports rejected rows; deduplicates by `(contract_ticker, timestamp)`.
   - Never fabricates candles or trades if an import contains only decision reports (plots sampled settlement reference points with gaps and labels them explicitly).
   - Enforces **zero look-ahead**: candles, decisions, trades, 2-bar confirmed dynamic levels, and outcomes are strictly sliced at `t <= replayClockMs`.

3. **Connected Read-Only Mode (Optional — Disabled by Default)**
   - Configured strictly via server-only environment variables / AI Studio Secrets (never exposed to browser bundles or logs).

### Server-Only Environment Variables

| Variable | Required | Description |
| :--- | :--- | :--- |
| `BTC_BRIDGE_URL` | For Connected mode | Trusted public `https://` origin of your external FastAPI read-only bridge (e.g. `https://btc15-bridge.example.com`). HTTP, `localhost`, loopback, link-local, metadata, and private RFC1918 hosts are blocked. |
| `BTC_BRIDGE_TOKEN` | Optional | Server-side `Bearer` token forwarded only in upstream `Authorization` headers. Redacted from all client errors and logs. |
| `BTC_BRIDGE_ENABLE_SHARED_PREVIEW` | Optional (`false` default) | Must be explicitly set to `"true"` only if shared preview access is protected. Connected mode stays disabled in unprotected shared previews. |

---

## Proposed External FastAPI Bridge Contract (New Integration Requirement)

> **Note:** The existing Python monitor writes local reports and does not currently expose HTTP. Connecting live data requires deploying a separate read-only FastAPI bridge reachable over public HTTPS.

All browser requests hit the same-origin Node.js proxy (`/api/bridge/*`), which permits **only GET requests** to these four fixed paths with validated query parameters, `redirect: "error"`, 5s timeout, 2 MB payload cap, per-IP rate limiting, and redacted errors:

### 1. `GET /v1/decision/latest`
Returns one raw decision report matching the Python engine contract:
```json
{
  "series": "KXBTC15M",
  "contract_ticker": "KXBTC15M-26DEC091415",
  "event_ticker": "KXBTC15M-26DEC091415",
  "title": "BTC 15-minute window",
  "open_time_utc": "2026-12-09T14:00:00Z",
  "close_time_utc": "2026-12-09T14:15:00Z",
  "timestamp": "2026-12-09T14:08:18Z",
  "time_remaining_seconds": 402,
  "target_price": 94300,
  "settlement_index": 94352.18,
  "settlement_index_source": "cf_benchmarks",
  "model_probability_up": 0.61,
  "model_probability_down": 0.39,
  "yes_bid": 0.57,
  "yes_ask": 0.59,
  "no_bid": 0.41,
  "no_ask": 0.43,
  "bid_ask_spread": 0.02,
  "fee_per_contract": 0.02,
  "yes_net_edge": 0,
  "no_net_edge": -0.06,
  "net_edge": null,
  "liquidity_score": 0.82,
  "forecast_confidence": 0.71,
  "recommendation": "NO TRADE",
  "reason": "The expected YES advantage is consumed by the ask and modeled fee.",
  "drivers": ["BTC above target", "No positive edge after modeled costs"],
  "approved_for_execution": false,
  "counts_as_edge_evidence": true
}
```
*Evidence Eligibility Rule:* In Connected mode, an eligible evidence label requires `settlement_index_source` in `["kalshi_api", "cf_benchmarks"]` **AND** `counts_as_edge_evidence === true`. Reports with `approved_for_execution === true` are rejected by both the Node proxy and the client evaluator.

### 2. `GET /v1/candles?interval=1m&limit=90`
Query params: `interval` must equal `1m`; optional integer `limit` (`1..240`).
```json
{
  "source": "coinbase_1m",
  "candles": [
    {
      "time_utc": "2026-12-09T14:07:00Z",
      "time_sec": 1765289220,
      "open": 94340.5,
      "high": 94358.0,
      "low": 94336.2,
      "close": 94352.18,
      "volume": 34.2,
      "source": "coinbase_1m"
    }
  ]
}
```

### 3. `GET /v1/trades?ticker=KXBTC15M-26DEC091415`
Query params: optional `ticker` (`^[A-Z0-9-]{3,48}$`), optional integer `limit` (`1..200`).
```json
{
  "source": "kalshi_api",
  "trades": [
    {
      "trade_id": "trd-90812",
      "timestamp": "2026-12-09T14:07:54Z",
      "time_sec": 1765289274,
      "contract_ticker": "KXBTC15M-26DEC091415",
      "venue": "Kalshi",
      "venue_kind": "kalshi_contract",
      "side": "YES",
      "price": 0.59,
      "quantity": 150,
      "source": "kalshi_api"
    }
  ]
}
```

### 4. `GET /v1/health`
```json
{
  "status": "ok",
  "decision_timestamp_utc": "2026-12-09T14:08:18Z",
  "candles_timestamp_utc": "2026-12-09T14:08:00Z",
  "trades_timestamp_utc": "2026-12-09T14:07:54Z"
}
```

---

## Freshness Policies & Export Format

- **Per-Feed Freshness:** Evaluated from upstream source timestamps against the active clock (not HTTP receipt time alone).
  - **Decision engine:** 30s default timeout (configurable in Settings; designed for a 10–15s monitor cadence). Exceeding timeout suppresses directional calls while retaining last known fields for audit.
  - **1m Candles:** 120s default freshness limit.
  - **Trade tape:** 300s quiet window; an inactive tape alone is marked `Quiet (OK)` and never treated as a dead connection.
- **Window Evidence Export (`btc15.window_export.v1`):** Click **Export** in the Decision Rail, Evidence Modal, or Replay bar. The exported JSON contains provenance, active UTC clock, raw engine report, displayed recommendation, suppression reasons, eligibility metadata, and strictly non-look-ahead window candles/trades — with `credentials_included: false`. Re-importing an exported file in Replay reproduces the snapshot isolated from Demo data.

---

## NorthStar Handoff

### Reference Repository Inspection
- `https://github.com/loganware05/bitcoin-data-collector` (commit `a9ce830ddb12d4d8a58c9ddae3254d4110d5ec18`) was not publicly accessible in full text from this sandbox; implementation proceeded strictly from the embedded data contract, fixture JSON, and December 9, 2026 forward packet specifications. No changes were made to the Python repository.

### Completed Features
- Single normalized state store and unified clock across all panels (`src/state/useTerminalStore.ts`).
- Modular pure domain layer (`clock`, `decision`, `format`, `levels`, `trades`, `performance`, `evidence`) decoupled from React UI.
- TradingView Lightweight Charts v5 interactive 1m candlestick + volume chart with synced active 15m window shading, 15m vertical dividers, amber dashed target price tag, blue settlement reference line, zero-look-ahead 2-bar swing levels (or engine levels when supplied), crosshair historical bar distinction, and sampled-points fallback for decision-only imports.
- Honest decision rail explaining model-vs-midpoint gap (`+3 pp`) vs zero after-fee net edge (`0¢`), crossed-quote rejection, stale suppression, atomic window rollover, and `"Exit model unavailable."` paper plan honesty.
- Lower evidence workspace with Large trades (Kalshi vs BTC spot separated, premium vs max payout), per-contract deduplicated Decisions log, isolated Paper results + Dec 9, 2026 historical benchmark, and per-feed Feed health.
- Replay view with `1×`/`5×`/`15×` playback, step, scrub, window picker, jump-to-decision, local JSON/JSONL/bundle import with rejected-row diagnostics, downloadable example bundle, and `btc15.window_export.v1` export.
- Hardened Node.js Express same-origin read-only proxy (`server/readOnlyProxy.ts`) disabled by default without secrets and blocked in unprotected shared previews.

### Tested Behaviors
- 15 automated unit tests (`npm test`) covering fixture math, null vs zero formatting, crossed quotes, stale feed suppression, inactive tape non-fatal status, ticker mismatch, `approved_for_execution=true` rejection, eligibility rules, countdown clamping & atomic rollover, zero-look-ahead replay and 2-bar level confirmation, malformed imports, export->reimport roundtrip, trade deduplication/premium math, disconnected mode suppression, and proxy SSRF/origin/query/rate-limit security.
- Live headless Chromium browser verification at desktop (`1440×900`, `1280×800`) and phone (`390×844`) viewports verifying the full walkthrough.

### Assumptions & Remaining Bridge Work
- **External FastAPI Bridge:** Still needs to be implemented and hosted behind a public HTTPS endpoint reading the Python monitor's output files/state and serving the four read-only `/v1/*` GET endpoints documented above.
- **Live Source Verification:** Live Kalshi/CF Benchmarks feed latency, quote depth, and exchange-origin timestamp accuracy cannot be verified until the external bridge is connected via `BTC_BRIDGE_URL`.
