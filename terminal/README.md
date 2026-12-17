# BTC / 15 — KXBTC15M Paper Decision Terminal

A desktop-first, permanently **paper-only** visual trading terminal and evidence auditor for monitoring a single Kalshi `KXBTC15M` 15-minute Bitcoin market. Designed as a second-opinion companion to the Python monitor/decision engine (`loganware05/bitcoin-data-collector`), with deterministic demo scenarios, zero-look-ahead local replay, versioned JSON evidence exports, and an optional server-side read-only bridge adapter.

No order placement, wallet, deposit, broker action, autonomous trading agent, or LLM forecast generation exists anywhere in this application.

---

## Local collector on this computer

The UI comes from [BTC-15 at 5163bf8](https://github.com/loganware05/BTC-15/tree/5163bf8aeeb60a3930f8536a1664fb0e2db91c19). This checkout contains the full app and an additional local reader. Use Node 22.13 or newer. From the collector root, run `npm --prefix terminal ci` once, then `npm --prefix terminal run collector`. Open http://127.0.0.1:4315 and look for **Local monitor** and **PAPER ONLY**. Set `PORT` to change the port.

The command builds the UI and starts a loopback-only Express server. The Python monitor runs separately. No server token or public service is needed. Keep the local server on a trusted machine and do not forward its port. Any local process able to connect can read the current paper data and recent simulated positions.

- The server checks `live_outputs/kxbtc15m` under both `BTC_KALSHI_REMOTE_ROOT` (default `/Volumes/Verdant_AI/btc_kalshi`) and `BTC_KALSHI_LOCAL_ROOT` (default `~/.local/share/verdant-btc-kalshi`). To read one directory instead, set `KXBTC15M_OUTPUT_DIR` to the absolute directory containing the tick files. A manual monitor launched from the repository with default arguments writes to `$PWD/live_outputs/kxbtc15m`.
- The initial scan can take several seconds on an external drive. The server caches immutable reports, checks new filename timestamps with a 15-second overlap and resets on remount. Restart the terminal after manually backfilling older files. The reader accepts regular `kxbtc15m_tick_YYYYMMDDTHHMMSSZ.json` files up to 128 KiB with explicit paper flags. The live reader ignores depth sidecars. Neither reader writes into the input directories.
- The UI polls every ten seconds by default. Source age is measured from the report timestamp. A missing, expired or conflicting report suppresses the active call. Check drive availability, the selected directory, UTC clock and monitor process if waiting persists. A stale report remains visible for audit. Shared preview mode blocks the local reader.
- The **Settlement samples** chart uses only measured settlement references. The spot chart shows a separate price series. The Python monitor alone supplies the paper decision.
- Local GET routes under `/api/bridge` are `/status`, `/history` (up to 200 decisions in the current window), `/decision/latest`, `/health` `/archive`, `/archive/<window-open-ms>` and, when online, `/market`. Tracking adds `/paper` for ledger status and results. The forward monitor adds `/experiment` for the independent three-strategy run. No query parameters are accepted. The browser receives normalized report fields. File paths and raw upstream warnings stay server-side.
- In Replay, select up to 200 JSON ticks together (5 MiB total), a single JSONL file, or a terminal export. Imported data is marked unverified. No file is uploaded. Store exported evidence privately.

## Replay a recorded book

In **Replay → Depth archive**, choose a completed UTC interval. The selector lists candidate windows from filenames, newest first. Loading starts at the last matched observation. Step backward, scrub, or jump to the first decision and press Play. A book appears only after its receipt time. The ladder expires after 15 seconds and the map clears at rollover. The archive works with `BTC15_OFFLINE=1`.

The server lists the latest 500 completed quarters with local `depth_v1` sidecars and refreshes the list after one minute. Keep the original tick in the parent directory with the same name. A pair must have matching paper report, timestamps, window and ticker. Missing, expired, misaligned, late or malformed records can leave a window empty. Conflicting copies and windows with over 200 candidate files are rejected. A window records only matched samples. The terminal does not resume the capture trial.

**Bid liquidity** shows the top ten resting bid levels on the selected side. Each 15-second column uses the latest available snapshot. Bids within each 5¢ band are added together, including the lower boundary and excluding the upper boundary. The logarithmic scale adapts to the largest visible band. Black indicates no sample. Move the pointer over the map or use the Time and Price sliders for the numeric value. No depth is interpolated. One-sided books retain their observed side. Historical bids cannot establish fills.

For portable replay, `books` on a bundle or `window_books` on an export contains records like `{"ticker":"KXBTC15M-EXAMPLE","receivedAt":1796825010000,"yes":[{"price":0.48,"size":15.5}],"no":[]}`. Use UTC epoch milliseconds, decimal dollars and descending, unique prices. A matching decision is required.

## Paper results

### Connected forward simulation

Choose **Connected → Paper results**. The loopback server checks the latest monitor report every ten seconds while it runs, even with the browser closed or another tab selected. No browser request starts a trade. Closing the server pauses both observation and reconciliation. On restart, the worker recovers unsettled positions and resumes with the current signal. It never backfills trades. Node 22 may show an experimental warning for its built-in SQLite module.

- **Eligibility.** The tracker uses the KXBTC15M v1 candidate filters, an eligible monitor source and the terminal’s default safety checks. It requires a fresh paper-only BUY YES or BUY NO report, at least 30 seconds remaining, forecast confidence of at least 0.65, net edge of at least 0.20 after the report fee, liquidity score of at least 0.50, spread at most 5¢ and a decision ask no higher than 95¢. The browser’s display preferences do not change the worker. An empty history can be normal.
- **Attempt.** A new public Kalshi book must have both sides and a positive spread up to 5¢. The simulated ask equals one dollar minus the best opposite bid. If it exceeds the decision ask or less than one whole contract is displayed, the attempt ends without a fill. Otherwise the tracker models up to five whole contracts at that price. A partial fill stays partial. Missing data can be retried. A recorded attempt blocks further entries for that ticker or quarter. This is a display-size simulation and cannot prove actual execution.
- **Limits.** Five unsettled markets or $50 in net realized losses for the current UTC day pause entries. A trade stays open until contract close and then pending until final confirmation. The monitor’s fee per contract and the v1 slippage rate of 5 basis points on entry cost are modeled separately. The terminal does not use the daily simulator's random fill or mark-to-mid model.
- **Reconciliation.** After close the worker reads the public market for the stored ticker. It requires finalized status, matching close time and strike, a valid settlement timestamp, positive expiration value, and consistent binary result and payout. Unavailable or conflicting records stay pending. One due record is checked per cycle. Retries occur after one minute during the first hour and hourly thereafter. Net USD equals winning payout ($1 per contract, otherwise $0) less entry cost, modeled fees and slippage. P&L is recognized when confirmed and charted by contract close. The display covers the most recent 200 attempts, including missed fills. Only settled positions count toward P&L.
- **Storage.** The ledger is `~/.local/share/btc15-terminal/paper-v1/tracker.sqlite`. It is independent of both daily strategy ledgers and clocks. Use a dedicated private directory (mode 0700) via `BTC15_PAPER_DIR` for a separate stream. Custom output or storage roots require an explicit paper directory to enable tracking. Use a different directory for fixtures. Stop the server before backup or restore. Keep the database private. A directory permission problem disables the ledger while the monitor remains readable.
- **Pause.** Start with `BTC15_PAPER_TRACKER=0 npm --prefix terminal run collector` to keep public market feeds without tracking. `BTC15_OFFLINE=1` disables both the worker and public requests. These modes hide the ledger and leave it untouched. There is no automatic service installation, credential use or live execution.

### Forward experiment

Open [Forward experiment](http://127.0.0.1:4315/#forward-experiment) on the local machine, or use **Connected → Paper results → Forward experiment**. The shortcut in the Local monitor bar opens the same view. **Paper tracker** returns to the terminal ledger and dated benchmark. The experiment runs independently of the browser. This view cannot start, stop or change the observer.

- **Original momentum** follows the first eligible momentum signal in each 15-minute market. **3–8 minutes left** waits for a qualifying signal in that time range. **Signal-price cap** shares the original signal and requires all five contracts at or below the signal ask. Overlapping attempts are separate comparisons. Do not sum them.
- Each filled position holds five simulated contracts to settlement with a modeled $0.10 entry fee. A dash means no value is available. Closed positions alone determine net, direction accuracy (correct side) and win rate (positive net). A flat close counts in both denominators. A missed entry can show the verified market outcome with no position result. Filter recent attempts by strategy or expand the cumulative settlement table. Times are UTC.
- The page refreshes about every ten seconds while open. Elapsed markets include limited and missing windows. A worker update over 90 seconds old is flagged separately from a fresh worker reporting old samples. Settlement-only and finished runs do not expect new samples. A transient read failure dates the last successful snapshot. Leaving the view clears that snapshot.
- The local server reads only `status.json` and `trades.csv` from one trusted `~/.local/share/btc15-research/forward-YYYYMMDD-*` directory. If multiple runs exist, set `BTC15_EXPERIMENT_DIR` to the absolute directory of one run and restart the terminal. An unavailable result can mean missing exports, incompatible schema or a refresh in progress. Check the observer and its publication times. The reader rejects links, oversized exports and inconsistent totals.
- Set `BTC15_EXPERIMENT_DIR=0` to hide the monitor. Custom report roots, a custom ledger or `BTC15_PAPER_TRACKER=0` disable automatic discovery. An explicit directory enables the view in these configurations. `BTC15_OFFLINE=1` always disables it. Remote proxy and shared preview servers cannot serve this local route. Keep the port and exports private.

### Replay and imports

Try **Replay** with the demo loaded and move the clock to the end for synthetic examples. Real monitor files contain decisions only. The terminal never infers trades from directional calls. The dated forward benchmark remains separate.

To analyze paper records, import a JSON bundle with `decisions` and one `outcomes` entry per contract, for example `{"contract_ticker":"KXBTC15M-EXAMPLE","close_time_utc":"2026-12-09T14:15:00Z","outcome":"YES","exit_status":"closed","settlement_price":94365,"paper_closed_pnl":1.80}`. Supply net P&L in USD after costs. Use the same ticker and close as the report. Mismatches and duplicate outcomes are excluded. Only closed results with finite net values and a YES or NO outcome count after the clock reaches close. The curve starts at zero and advances per contract in close order. Drawdown measures the decline from the running peak. Win rate and mean include flat closes. Missing markets, no-trade windows and unresolved exits contribute no P&L.

## Market feeds in Connected mode

When the terminal has an active contract, the local server reads public market data over HTTPS. Coinbase receives requests for BTC-USD. Kalshi receives the active ticker. The server sends no monitor files or credentials. Run `BTC15_OFFLINE=1 npm --prefix terminal run collector` to disable those requests and use the original local reader.

- **Coinbase BTC-USD · 1m** shows up to 90 completed [one-minute candles](https://docs.cdp.coinbase.com/api-reference/exchange-api/rest-api/products/get-product-candles) with volume. The timestamp marks the start of the minute. The latest spot price uses a [Coinbase trade](https://docs.cdp.coinbase.com/api-reference/exchange-api/rest-api/products/get-product-trades) no more than 30 seconds old. Spot never replaces the settlement reference. Missing or stale candles switch the chart back to samples. Toggle levels and trade markers on demand.
- **Trade tape** separates [Kalshi prints](https://docs.kalshi.com/api-reference/market/get-trades) from BTC-USD trades. Kalshi prices follow the taker's YES or NO side. Coinbase reports the maker side, so the tape displays the opposite side as the aggressor. Each request reads up to 100 prints per venue. The browser retains up to 200 distinct prints per venue in memory. Polling resumes five seconds after each response. Busy intervals may have gaps.
- **Kalshi depth** displays up to ten [bid levels](https://docs.kalshi.com/api-reference/market/get-market-orderbook) per outcome. Size bars share one scale. The implied ask equals one dollar minus the opposing best bid. A missing side stays empty. Locked, crossed and stale ladders are hidden. The age measures time since local receipt, with a 15-second limit. Displayed size cannot guarantee a fill.
- **Feed failure** leaves the Python decision independent. An unavailable active window clears contract data. Check Feed health and the tape and depth status labels. Only the current snapshot is held by the server. Public reads time out after four seconds and each response is capped at 512 KiB. No new daemon or historical store is installed.
- **Replay** includes completed candles and sampled prints in a window export. The browser also keeps up to 200 received books in memory until you leave Connected or the contract changes. Window exports include these in `window_books`. Replaying an export requires no external requests. Source times bound visibility and the import remains unverified.

## Development commands inside terminal/

```bash
npm ci
npm run dev      # Starts Express + Vite dev server on http://localhost:3000
npm run lint     # Runs TypeScript type checking (tsc --noEmit)
npm run build    # Builds production frontend bundle into dist/
npm test         # Runs node:test automated test suite via tsx
```

---

## Modes & Credentials

1. **Demo Mode (default for npm run dev)**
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

3. **Remote HTTPS bridge (optional)**
   - Configured strictly via server-only environment variables / AI Studio Secrets (never exposed to browser bundles or logs).

### Server-Only Environment Variables

| Variable | Required | Description |
| :--- | :--- | :--- |
| `BTC_BRIDGE_URL` | For remote mode | Trusted public `https://` origin of your external FastAPI read-only bridge (e.g. `https://btc15-bridge.example.com`). HTTP, `localhost`, loopback, link-local, metadata, and private RFC1918 hosts are blocked. |
| `BTC_BRIDGE_TOKEN` | Optional | Server-side `Bearer` token forwarded only in upstream `Authorization` headers. Redacted from all client errors and logs. |
| `BTC_BRIDGE_ENABLE_SHARED_PREVIEW` | Optional (`false` default) | Must be explicitly set to `"true"` only if shared preview access is protected. Connected mode stays disabled in unprotected shared previews. |

---

## Optional remote bridge contract

The following contract applies only to an independently hosted remote bridge. The local collector command uses its own file reader and ignores the remote URL and token.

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

### Timed paper decision

In the local Connected terminal with the forward experiment enabled, turn on **3–8 minutes left** above Paper decision. The switch starts off. It replaces the primary banner with the first recorded timed YES or NO for the current contract. The observer checks 3:00 through 8:00 remaining, inclusive. The index must be within $20 of strike, strictly above and rising for YES or strictly below and falling for NO, compared with the latest eligible sample 30–55 seconds earlier.

The UTC time, time left and ask describe the signal when it occurred. A missed paper fill still has a signal. The display polls every ten seconds, retains recorded signals after 3:00 until rollover while the feed is healthy, and hides them on stale or unavailable data. It depends on the existing fixed-duration observer. The metrics, plan, evidence and export below still describe the base engine. Switching views never places orders or changes either experiment. Demo, Replay and offline modes omit the switch.

### Optional research clock

For a future separately approved local collector, set BTC15_CLOCK_ROOT to the canonical absolute path of a private, operator-owned directory. Set BTC15_CLOCK_RUN to the registered lowercase 32-hex run ID. The file must be in the run ID subdirectory and named status.json. Keep that directory inaccessible to untrusted writers. The recorder publishes it atomically. The server reads only this summary and never opens the journal. Omit either setting to disable the feature. Older and offline servers, Demo and Replay omit the indicator.

Research clock describes only the selected research recorder. Checking includes waiting for a second advancing heartbeat or a new snapshot. Healthy requires a fresh consensus and recording heartbeat. Degraded means refresh failed while earlier trust remains valid. Paused blocks recording until revalidation. Ended means the operator stopped. Unavailable includes missing, malformed or stale status. A final status also expires after 30 seconds. The readout does not certify paper decisions, the forward experiment or permission to trade.
