# Bitcoin Data Collector

A decision-grade pipeline for Bitcoin market intelligence and Kalshi-style probability forecasts. The system collects multi-source BTC data, produces explainable rule-based signals, engineers ML features (including liquidity sweeps and IFVG indicators), trains calibrated classifiers, and runs a live loop that fuses rule + ML outputs into conservative trade recommendations.

**This project generates recommendations only — it does not execute trades.**

## BTC / 15 paper terminal

Use Node 22.13 or newer and the existing KXBTC15M paper monitor. Run from this checkout.

```sh
npm --prefix terminal ci
npm --prefix terminal run collector
```

Open [BTC / 15 on this computer](http://127.0.0.1:4315). Connected mode reads the current contract from disk. It shows recorded settlement samples, model probabilities, bid/ask quotes, costs and the engine's paper decision. While a contract is active, the server also reads public Coinbase BTC-USD minute candles and trades, Kalshi trades and bid depth. To keep Connected mode entirely local, run `BTC15_OFFLINE=1 npm --prefix terminal run collector`. Demo and file Replay also work offline. Press Ctrl+C to stop the terminal independently of the monitor.

The local server also tracks simulated fills while running, even when you close the browser. Open **Connected → Paper results** for attempts, pending settlements and net history. The tracker uses a separate private SQLite file and public data. Set `BTC15_PAPER_TRACKER=0` to disable it. No live orders are possible.

See [setup, data sources and troubleshooting](terminal/README.md) and the [desktop](docs/evidence/btc15-market-feeds/connected.png) and [mobile](docs/evidence/btc15-market-feeds/mobile.png) fixture screenshots.

### Agent skill on Agensi

Use the packaged five-skill workflow in Claude, ChatGPT, Cursor, or any Agensi-compatible agent:

**[BTC Kalshi Market Intel Pack](https://www.agensi.io/skills/btc-kalshi-market-intel-pack)** — security-scanned on Agensi ($15). Collect → rule signal → guarded BUY YES / BUY NO / NO TRADE. Research only; no order routing.

Promotion / Sellbird copy: [`docs/promotion/`](docs/promotion/).

## What it does

1. **Collect** — Pull price, liquidity, derivatives, on-chain, sentiment, and macro data from public APIs with graceful degradation.
2. **Signal (rules)** — Deterministic scoring and 24h up/down/range probabilities from the snapshot schema.
3. **Features + ML** — Build numeric features from 15m candles + snapshot fields; train interpretable models with time-series validation and calibration.
4. **Fuse + map** — Combine rule and ML probabilities; compare to a manual market-implied probability to compute edge and BUY YES / BUY NO / NO TRADE.
5. **Evaluate** — Log predictions live, backfill realized outcomes, and monitor rolling accuracy and calibration drift.

## Architecture

```mermaid
flowchart TD
  collector[btc_market_intel_collector] --> snapshot[Snapshot JSON]
  snapshot --> ruleSignal[signal_engine]
  snapshot --> candles[Candles 15m]
  candles --> indicators[indicator_engine]
  snapshot --> features[feature_engineering]
  indicators --> features
  features --> model[ml_model]
  ruleSignal --> fusion[kalshi_mapper]
  model --> fusion
  fusion --> decision[Decision JSON]
  decision --> eval[eval_utils]
```

## Requirements

- Python 3.11+
- See `requirements.txt` for core dependencies (`pandas`, `numpy<2`, `scikit-learn`, etc.)
- `httpx`, `python-dotenv` (included in `requirements.txt`)

```bash
python -m venv .venv
source .venv/bin/activate   # Windows: .venv\Scripts\activate
pip install -r requirements.txt
```

Optional: set `COINGECKO_API_KEY` in a `.env` file for higher CoinGecko rate limits.

Optional (AHF-P03 exchange netflow): set `COMPASS_EXCHANGE_FLOW_PROVIDER=file` to
load `fixtures/exchange_flow_btc.json`, or set `GLASSNODE_API_KEY` (and optionally
`COMPASS_EXCHANGE_FLOW_PROVIDER=glassnode`) for live Glassnode exchange
inflow/outflow. Default is off (fields remain `null`). Never commit API keys.

## Quick start

### 1. Collect a snapshot

```bash
python btc_market_intel_collector.py --output-dir outputs
```

Writes timestamped JSON (and optional CSV) under `outputs/`. Each snapshot includes `market_data.candles_15m` for reproducible feature engineering.

### 2. Run the rule-based signal engine

```bash
python signal_engine.py outputs/btc_market_intel_<timestamp>.json --pretty
```

Or use the example runner:

```bash
python examples/run_signal_engine.py outputs/btc_market_intel_<timestamp>.json
```

### 3. Backtest rule probabilities (needs history)

Point-in-time snapshots in `outputs/` can be backtested once you have enough files spaced across your horizon:

```bash
python backtester.py outputs --horizon-hours 24 --plot-dir backtest_plots
```

For the small bundled sample set, use a shorter horizon:

```bash
python examples/run_backtest.py --input outputs --horizon-hours 1
```

### 4. Train an ML model

Build a labeled dataset from a directory of snapshots (or CSV), train with time-series CV, calibrate on a holdout tail, and save artifacts under `models/`:

```bash
python ml_model.py outputs --model-family logreg --horizon-hours 24
```

Model families: `logreg` (default), `decision_tree`, `hgb`.

#### Multi-horizon training (hourly scanner)

The hourly event scanner loads **one model per horizon** from subdirectories under a base models path. Train each horizon separately:

| Horizon | `--horizon-hours` | `--models-dir` |
|---------|-------------------|----------------|
| 15m | `0.25` | `models/15m` |
| 30m | `0.5` | `models/30m` |
| 60m | `1` | `models/60m` |
| 4h | `4` | `models/4h` |
| 24h | `24` | `models/24h` |

```bash
python ml_model.py outputs --model-family logreg --horizon-hours 0.25 --models-dir models/15m
python ml_model.py outputs --model-family logreg --horizon-hours 0.5  --models-dir models/30m
python ml_model.py outputs --model-family logreg --horizon-hours 1    --models-dir models/60m
python ml_model.py outputs --model-family logreg --horizon-hours 4    --models-dir models/4h
python ml_model.py outputs --model-family logreg --horizon-hours 24   --models-dir models/24h
```

For production scans on Verdant storage, point the scanner at the shared base directory (see §7 and §10).

### Verdant data root

All Verdant paths resolve from `--data-root` or the `BTC_KALSHI_ROOT` environment variable (default: `/Volumes/Verdant_AI/btc_kalshi`):

```
/Volumes/Verdant_AI/btc_kalshi/
  snapshots/          # btc_market_intel_*.json
  models/15m..24h/    # per-horizon model_*.joblib + manifest.json
  hourly_outputs/     # scan_*.json / scan_*.csv
  datasets/           # labeled CSV exports
  snapshot_daemon_health.jsonl
```

Use `python verdant_paths.py` is not needed — import from `verdant_paths` or pass `--data-root` on CLI tools.

### 5. Run the live loop

Runs the collector, fuses rule + latest saved model, and appends to `live_outputs/predictions_log.jsonl`. Pass a manual market-implied probability to enable edge-based recommendations:

```bash
python live_runner.py --once --market-implied-prob 0.52
```

Continuous mode (default interval: 15 minutes):

```bash
python live_runner.py --interval-seconds 900 --market-implied-prob 0.52
```

If no model exists or candles are missing, the runner degrades to rule-only and logs warnings.

### 6. Scan live Kalshi BTC markets (recommendation only)

Fetches open BTC-related Kalshi contracts, compares fused model probabilities to market-implied mids, and ranks opportunities. **Does not place trades.**

```bash
# Full scan: collect snapshot + Kalshi markets + rank
python examples/run_kalshi_scan.py

# Use an existing snapshot (faster)
python examples/run_kalshi_scan.py --snapshot outputs/btc_market_intel_<timestamp>.json

# Skip collector
python examples/run_kalshi_scan.py --no-collect --snapshot outputs/btc_market_intel_<timestamp>.json
```

Output: `live_outputs/kalshi_scans/scan_<UTC>.json` plus a summary table (ticker, edge, recommendation).

### 7a. KXBTC15M 15-minute decision engine (paper only)

Dedicated path for Kalshi **15-minute BTC** markets (`KXBTC15M`), e.g. target UP/DOWN contracts. Settlement-aligned probability + fee-aware edge; defaults to **NO TRADE** when index/target/quotes/time are missing. **Does not place orders.** Separate from hourly `paper_buy_no_v1`.

```bash
# Fixture decision report
python3 kxbtc15m_decision_engine.py --fixture tests/fixtures/kxbtc15m/market_pack.json

# Optional live read-only monitor tick (10s default poll when looping)
python3 kxbtc15m_monitor.py --once --spot-proxy 65000 --output-dir live_outputs/kxbtc15m

# Contract-specific time-ordered train/eval on labeled fixtures
python3 kxbtc15m_ml.py --labels tests/fixtures/kxbtc15m/settlement_labels.json

# Separate paper strategy tick (never shares paper_buy_no_v1 day clock)
python3 scripts/execution-gate/phase_b_kxbtc15m_paper_tick.py \
  --state-dir .agent/evidence/execution-gate-evidence/paper-kxbtc15m

# Live-readiness pipeline (LaunchAgents; still no live money)
./scripts/verdant/ensure_verdant_jobs.sh --check
# Install/reload adds:
#   com.verdant.btc-kalshi.kxbtc15m-monitor      (StartInterval 15s)
#   com.verdant.btc-kalshi.kxbtc15m-paper-tick   (daily 23:50 local)
./scripts/verdant/ensure_verdant_jobs.sh
./scripts/execution-gate/phase_a_kxbtc15m.sh
```

**Paper input integrity (#53).** New KXBTC15M reports use `input_version=1`.
An eligible snapshot needs a matching contract, explicit UTC window, quote timestamp
(`quote_time`), local receipt, both bids and positive displayed size on each side.
A bid size can also be supplied by the opposite ask size in the same snapshot.
YES ask equals one dollar minus the best NO bid and vice versa. Derived prices,
sizes and origins appear under `quote`. An independently timestamped BRTI value
from the signed current-values request is required. Both observations must arrive
by the decision within 30 seconds of their source times and within five seconds
of one another by receipt. No later book can repair an earlier report.

**Activation risk.** The ordinary market listing may omit `quote_time`. The adapter
does not infer it from `updated_time`. Without this evidence the engine returns
`NO TRADE` and null edges, potentially for every window. This version has been
tested offline only. Do not enable collection or replace the observer as part of #53.

Inspect `reason_codes` for input failures. Operator, spot, file and fixture values
cannot earn verified days. Source strings alone never qualify. Legacy reports
remain readable and excluded from new verified counts. Phase A still requires
at least 14 eligible days and 50 settled labels. Live execution remains denied.
See [evidence and rollback](.agent/evidence/btc15-signal-integrity/README.md).

```bash
python3 scripts/execution-gate/kxbtc15m_validation_status.py \
  --decision-dir /Volumes/Verdant_AI/btc_kalshi/live_outputs/kxbtc15m \
  --out .agent/evidence/kxbtc15m-real-market-validation/validation_status.json
```

### 7. Hourly BTC event scanner (recommendation only)

Level-3 automation for Kalshi **hourly BTC threshold** contracts such as `"BTC price today at 3 PM EDT"` or `"Bitcoin above $78,000 at 4 PM EDT"`. The scanner:

1. Fetches active `KXBTCD` hourly markets
2. Parses target time, strike, and direction
3. Selects the best model horizon (15m / 30m / 60m / 4h / 24h) from time remaining
4. Loads the **horizon-matched** ML model from `{models_base_dir}/{horizon}/` (rule-only fallback if missing)
5. Estimates fair-value YES/NO probability using strike-distance CDF + rule + ML + orderbook fusion
6. Compares model probability to Kalshi market mid
7. Outputs conservative **BUY YES**, **BUY NO**, or **NO TRADE** recommendations

**Does not execute trades or connect to order placement.**

```bash
# Full hourly scan (collect snapshot + scan + rank) — Verdant production paths
python hourly_event_scanner.py \
  --data-root /Volumes/Verdant_AI/btc_kalshi \
  --event-filter "BTC price today" \
  --conservative \
  --min-edge 0.10 \
  --min-confidence 0.65 \
  --output-dir /Volumes/Verdant_AI/btc_kalshi/hourly_outputs

# Explicit paths (equivalent)
python hourly_event_scanner.py \
  --event-filter "BTC price today" \
  --conservative \
  --min-edge 0.10 \
  --min-confidence 0.65 \
  --collect-output-dir /Volumes/Verdant_AI/btc_kalshi/snapshots \
  --models-base-dir /Volumes/Verdant_AI/btc_kalshi/models \
  --output-dir /Volumes/Verdant_AI/btc_kalshi/hourly_outputs

# Use existing snapshot
python hourly_event_scanner.py --no-collect --snapshot outputs/btc_market_intel_<timestamp>.json \
  --models-base-dir /Volumes/Verdant_AI/btc_kalshi/models
```

**Important:** `--models-base-dir` must point at trained per-horizon models. Without it, the scanner defaults to `{repo}/models/` and falls back to rule-only fusion.

Optional flags: `--min-edge 0.10`, `--min-confidence 0.65`, `--max-spread 0.08`, `--min-liquidity-score 0.50`, `--collect-output-dir`, `--snapshots-dir` (alias), `--data-root`.

`--models-dir` is a deprecated alias for `--models-base-dir`.

When a horizon subdirectory has no saved model, the scanner falls back to rule-only fusion for that contract and logs a warning. Recommendations remain conservative (**NO TRADE** by default when edge/confidence guards fail).

Output: `hourly_outputs/scan_<UTC>.json` and `.csv` with ranked `buy_yes`, `buy_no`, and `no_trade` buckets.

#### How YES/NO edge is calculated

- `yes_edge = model_yes_probability - market_yes_probability`
- `no_edge = model_no_probability - market_no_probability`
- **BUY YES** when `yes_edge > 10%` and confidence > 65% (and liquidity/spread guards pass)
- **BUY NO** when `no_edge > 10%` and confidence > 65%
- Otherwise **NO TRADE** (default)

Strike probability uses a transparent lognormal approximation: scale annualized volatility to the selected horizon, apply directional drift from the rule engine composite score, then compute `P(price > strike)` via the normal CDF. Results are blended with rule (20%), ML (30%), strike-distance (40%), and orderbook quality (10%) — weights are configurable in `hourly_probability_model.FusionWeights`.

#### Why NO TRADE is the default

The hourly scanner is intentionally conservative. Recommendations are suppressed when edge or confidence is insufficient, the bid-ask spread is too wide, liquidity is poor, contract parsing is uncertain, or too little time remains before settlement. This reduces false positives from model/market mismatch or thin markets.

#### Example JSON output (truncated)

```json
{
  "timestamp": "2026-05-27T14:30:00+00:00",
  "btc_price": 76448.91,
  "ranked": {
    "buy_yes": [{
      "contract_ticker": "KXBTCD-26MAY2717-T77000.99",
      "contract_title": "Bitcoin above $77,000 at 5 PM EDT",
      "target_time_edt": "2026-05-27 05:00 PM EDT",
      "time_to_expiry_minutes": 42,
      "strike_price": 77000,
      "selected_horizon": "60m",
      "market_yes_probability": 0.37,
      "model_yes_probability": 0.51,
      "yes_edge": 0.14,
      "confidence": 0.72,
      "recommendation": "BUY YES",
      "key_drivers": [
        "Model YES probability is 14 percentage points above market YES price.",
        "Liquidity is acceptable and spread is within threshold."
      ],
      "warnings": []
    }],
    "buy_no": [],
    "no_trade": []
  }
}
```

**Disclaimer:** This tool produces research and decision-support signals only. It is not financial advice and does not place trades on Kalshi or any exchange.

For general multi-contract scanning (all `KXBTC`/`KXBTCD` markets, 12h/24h proxies), use `examples/run_kalshi_scan.py` instead.

#### Kalshi credentials (optional)

Public market data and **live settlement label harvest** work without credentials.
Signed credentials unlock CF Benchmarks **BRTI** via Kalshi’s `/cfbenchmarks/values` passthrough
(subject to the input checks above). Set in `.env` or LaunchAgent env (never commit secrets):

| Variable | Description |
|----------|-------------|
| `KALSHI_API_BASE` | API base URL (default: `https://api.elections.kalshi.com/trade-api/v2`) |
| `KALSHI_API_KEY_ID` | API key ID (optional; required for CF BRTI) |
| `KALSHI_PRIVATE_KEY_PATH` | Path to RSA or Ed25519 private key PEM (optional; required for CF BRTI) |
| `KALSHI_BTC_SERIES_TICKER` | Optional single series filter; default scans `KXBTC` and `KXBTCD` (15m uses `fetch_kxbtc15m_markets`) |

If credentials are missing, the client soft-fails CF fetch and continues with public `GET /markets`
plus spot/snapshot cascade (`exchange_spot_proxy`, not edge-eligible). CF passthrough also requires
Kalshi account entitlement for Benchmarks data.

Label harvest / dual-floor status:

```bash
./scripts/verdant/kxbtc15m_labels.sh
```

#### Edge and NO TRADE (general Kalshi scan)

**Edge** = `model_probability - market_implied_probability` (YES mid from bid/ask). Positive edge means the model sees a higher chance than the market; negative edge favors **BUY NO**.

**NO TRADE** is the conservative default when:

- Market implied probability is missing
- \|edge\| is below the minimum (default **3%**)
- Model confidence is below **0.55**
- Contract title parsing is uncertain (`unknown` type or low mapping confidence)
- Liquidity is poor (wide spread or low liquidity score)
- Rule and ML models disagree materially

This matches the guardrails in `kalshi_mapper.py`. Rankings are research signals only — not execution instructions.

### 8. Evaluate live performance

After outcomes are backfilled (automatic in the live loop once the 24h horizon passes):

```bash
python eval_utils.py --predictions-log live_outputs/predictions_log.jsonl --outcomes-log live_outputs/outcomes_log.jsonl
```

Reports rolling accuracy, Brier score, log loss, calibration gaps, and `retrain_recommended` when drift thresholds are exceeded.

### 9. Build labeled dataset on Verdant_AI

Export ML training labels and a full decision dataset (rule + ML fusion, edge, recommendations) to the external volume. Requires enough snapshot history for your horizon (e.g. 24h labels need files spanning at least one day).

**Layout on the volume:**

```
/Volumes/Verdant_AI/btc_kalshi/
  datasets/
    labeled_features_{UTC}.csv
    decision_dataset_{UTC}.csv
    dataset_manifest_{UTC}.json
  market_probs/
    market_probs.csv    # your sidecar (one row per snapshot timestamp)
```

**Steps:**

1. Collect snapshots into `outputs/` (or copy `live_outputs/snapshots/`).
2. Train a model: `python ml_model.py outputs --horizon-hours 24`
3. Copy `examples/market_probs.template.csv` to `/Volumes/Verdant_AI/btc_kalshi/market_probs/market_probs.csv` and add a `market_implied_prob` (0–1) per snapshot timestamp.
4. Export:

```bash
python dataset_builder.py outputs \
  --output-dir /Volumes/Verdant_AI/btc_kalshi/datasets \
  --market-probs-csv /Volumes/Verdant_AI/btc_kalshi/market_probs/market_probs.csv \
  --horizon-hours 24
```

**Sidecar CSV** (required columns: `timestamp`, `market_implied_prob`; optional: `contract_hint`, `notes`). Timestamps are matched with nearest-neighbor join within 5 minutes (configurable via `--market-match-tolerance-minutes`). Rows without a sidecar match get `edge` null and **NO TRADE**.

**Decision CSV columns** include `rule_p_*`, `ml_p_*`, `fused_p_*`, `market_implied_prob`, `edge`, `recommendation` (`BUY YES` / `BUY NO` / `NO TRADE`), and realized `y_true` for evaluation.

Use `--labeled-only` or `--decision-only` for partial exports. For a short bundled sample, use `--horizon-hours 1`.

**Label vs rule band:** ML labels use ±1% (`TrainConfig.range_threshold_pct`); rule range probabilities use ±0.5% (`SignalEngineConfig.range_band_pct`). The manifest JSON records both.

### 10. Verdant multi-horizon pipeline

End-to-end orchestration for snapshot collection, multi-horizon training, hourly scanning, and interpretation on the Verdant volume.

**Build snapshot history (15-minute cadence):**

```bash
# Daemon (runs until Ctrl+C)
python snapshot_daemon.py --data-root /Volumes/Verdant_AI/btc_kalshi --interval-seconds 900

# One-shot collection
python snapshot_daemon.py --data-root /Volumes/Verdant_AI/btc_kalshi --once
```

**Preflight (check mount, snapshot span, per-horizon labeled row counts):**

```bash
python pipeline_preflight.py --data-root /Volumes/Verdant_AI/btc_kalshi
```

**Train all horizons on Verdant snapshots:**

```bash
python ml_model.py /Volumes/Verdant_AI/btc_kalshi/snapshots --model-family logreg --horizon-hours 0.25 --models-dir /Volumes/Verdant_AI/btc_kalshi/models/15m
# ... repeat for 0.5, 1, 4, 24 → models/30m, 60m, 4h, 24h
```

Each train writes `manifest.json` in the horizon subdirectory alongside `model_*.joblib`.

**Full pipeline (preflight → collect → train OK horizons → scan → interpret):**

```bash
python examples/run_verdant_pipeline.py --data-root /Volumes/Verdant_AI/btc_kalshi
```

**Interpret latest scan output:**

```bash
python scan_interpreter.py --data-root /Volumes/Verdant_AI/btc_kalshi
# or: python scan_interpreter.py /Volumes/Verdant_AI/btc_kalshi/hourly_outputs/scan_<UTC>.json
```

The orchestrator uses horizon-aware `--range-threshold-pct` for short horizons (15m: 0.3%, 30m: 0.5%, 60m: 0.7%, 4h/24h: 1%).

#### Scheduled automation (launchd)

Shell scripts and macOS `launchd` plists live under [`scripts/verdant/`](scripts/verdant/). They use `BTC_KALSHI_ROOT` (default `/Volumes/Verdant_AI/btc_kalshi`) and Anaconda Python (`/opt/anaconda3/bin/python`).

| Script | Role |
|--------|------|
| `scripts/verdant/snapshot_daemon.sh` | 15-minute snapshot collection |
| `scripts/verdant/weekly_retrain.sh` | Preflight → multi-horizon train → dataset export → settlement eval → **fit probability calibrator** |
| `scripts/verdant/hourly_scan.sh` | Hourly Kalshi scan + interpretation (uses latest snapshot) |
| `scripts/verdant/install_launchd.sh` | Install plists into `~/Library/LaunchAgents/` |

**Install plists (one-time):**

```bash
chmod +x scripts/verdant/*.sh
./scripts/verdant/install_launchd.sh
```

**Activate scheduled jobs:**

```bash
launchctl load ~/Library/LaunchAgents/com.verdant.btc-kalshi.snapshot-daemon.plist
launchctl load ~/Library/LaunchAgents/com.verdant.btc-kalshi.weekly-retrain.plist
launchctl load ~/Library/LaunchAgents/com.verdant.btc-kalshi.hourly-scan.plist
```

**Schedules (UTC):**

| Job | Schedule |
|-----|----------|
| Snapshot daemon | Always on (KeepAlive) |
| Weekly retrain | Sunday 06:00 |
| Hourly scan | Daily 12:00–23:00 (:00); Mon–Fri also 14:00–20:00 (:30). Logs: `~/Library/Logs/verdant/` |

Logs: `$BTC_KALSHI_ROOT/logs/*.log`. Unload with `launchctl unload <plist-path>`.

**Manual equivalents:**

```bash
./scripts/verdant/weekly_retrain.sh
./scripts/verdant/hourly_scan.sh
```

#### Settlement probability calibration

Historical scans were almost entirely **NO TRADE** (confidence guard), which inflated the reported calibration gap when those abstentions were scored like committed predictions.

- **`kalshi_settlement_eval.py`** reports calibration **slices**: `all_settled`, `actionable` (BUY YES/NO), and `no_trade_excluded` (primary metric).
- **`settlement_label_store.py`** batch-loads scans and caches **unique-ticker** settlement outcomes under `{data_root}/settlement_cache/`.
- **`probability_calibration.py`** fits an isotonic recalibrator and saves it to `{models}/calibration/`.
- **Eval and fit must run in separate processes** (avoids weekly-retrain OOM). `weekly_retrain.sh` always evals; fit is opt-in via `SETTLEMENT_FIT_ENABLE=1`.

**Evaluate (and refresh cache)** — preferred weekly path:

```bash
python kalshi_settlement_eval.py \
  --mode eval \
  --scan-dir /Volumes/Verdant_AI/btc_kalshi/hourly_outputs \
  --models-base-dir /Volumes/Verdant_AI/btc_kalshi/models \
  --cache-dir /Volumes/Verdant_AI/btc_kalshi/settlement_cache \
  --since 2026-08-28 \
  --report-out /Volumes/Verdant_AI/btc_kalshi/logs/settlement_eval.json
```

**Fit calibrator from cache only** (second process; after gate review):

```bash
python kalshi_settlement_eval.py \
  --mode fit \
  --models-base-dir /Volumes/Verdant_AI/btc_kalshi/models \
  --cache-dir /Volumes/Verdant_AI/btc_kalshi/settlement_cache
```

Convenience wrapper for the Aug 28+ window:

```bash
./scripts/verdant/settlement_aug28_window.sh
SETTLEMENT_FIT_ENABLE=1 ./scripts/verdant/settlement_aug28_window.sh
```

Use `--include-no-trade-calibration` only if you want NO TRADE rows in the primary gap metric (not recommended).

## Testing

Run the pytest suite from the repo root:

```bash
pytest tests/
```

Hourly scanner tests cover horizon selection, multi-horizon model routing, ML penalty behavior, and safe NO TRADE fallback when models are unavailable.

## Project layout

| Module | Role |
|--------|------|
| `btc_market_intel_collector.py` | Multi-source data collection and unified snapshot schema |
| `signal_engine.py` | Explainable rule engine → score, direction, 24h probabilities |
| `indicator_engine.py` | Liquidity sweeps + IFVG features on 15m candles |
| `feature_engineering.py` | ML feature row from snapshot + candles + indicators |
| `ml_model.py` | Dataset build, train/calibrate, persist, explain, importance |
| `kalshi_mapper.py` | Fuse rule/ML probs → edge and recommendation |
| `kalshi_client.py` | Kalshi API fetch + normalized market objects |
| `contract_mapper.py` | Parse BTC contract titles → model probability keys |
| `strategy_ranker.py` | Rank multi-contract opportunities vs market implied prob |
| `event_target_parser.py` | Parse hourly BTC event titles → strike, time, direction |
| `kalshi_orderbook_features.py` | Kalshi orderbook normalization, liquidity, guardrails |
| `hourly_probability_model.py` | Multi-horizon strike CDF + rule/ML/orderbook fusion |
| `multi_horizon_model_router.py` | Route horizon keys to per-horizon model directories |
| `hourly_fair_value_engine.py` | YES/NO edge, conservative BUY YES/NO/NO TRADE logic |
| `hourly_event_scanner.py` | Hourly event scan orchestrator + CLI (recommendation only) |
| `verdant_paths.py` | Resolve Verdant data root and directory layout |
| `pipeline_preflight.py` | Snapshot audit and per-horizon training readiness |
| `snapshot_daemon.py` | Scheduled snapshot collector for Verdant storage |
| `scan_interpreter.py` | Interpret scan JSON: actionable recs + NO TRADE breakdown |
| `examples/run_verdant_pipeline.py` | End-to-end Verdant pipeline orchestrator |
| `decision_utils.py` | Shared rule-probability extraction and confidence helper |
| `dataset_builder.py` | Batch labeled/decision CSV export to Verdant_AI |
| `live_runner.py` | Live loop, degraded mode, prediction/outcome logs |
| `eval_utils.py` | Rolling metrics and retrain warnings from live logs |
| `probability_calibration.py` | Settlement isotonic recalibration for hourly YES probabilities |
| `kalshi_settlement_eval.py` | Scan vs Kalshi settlement accuracy + calibrator fit/eval |
| `backtester.py` | Historical evaluation of rule-engine probabilities |
| `metrics.py` | Shared accuracy, Brier, log loss, calibration helpers |

## Snapshot schema (high level)

Snapshots are JSON objects with stable keys, including:

- `price_data`, `volume_data`, `liquidity_data`, `derivatives_data`
- `on_chain_data`, `sentiment_data`, `macro_data`
- `market_data.candles_15m` — list of `{timestamp, open, high, low, close, volume}`
- `source_health` — per-source status for confidence haircuts
- `signals` — derived boolean flags (volume spike, low liquidity, etc.)

## Kalshi decision output

When `market_implied_prob` is provided, `kalshi_mapper` returns objects like:

```json
{
  "contract": "up",
  "probability": 0.58,
  "market_implied_prob": 0.52,
  "edge": 0.06,
  "confidence": 0.61,
  "recommendation": "BUY YES",
  "key_factors": ["..."],
  "ml_explanation": ["ret_log_24h (+0.12)", "..."],
  "warnings": []
}
```

Without market implied probability, `edge` is `null` and recommendation is **NO TRADE** (conservative default).

## Data sources

Public APIs with fallbacks where noted:

- **Spot / candles / order book** — Binance (primary), Coinbase (fallback)
- **Aggregates** — CoinGecko
- **Derivatives** — Binance Futures (OI, funding, liquidations)
- **On-chain** — Blockchain.com charts
- **Sentiment** — Alternative.me Fear & Greed
- **Macro correlations** — CoinGecko BTC series + FRED (SPX, gold, NASDAQ)

Some fields are intentionally `null` with TODO notes (ETF flows, exchange flows, options IV) until paid feeds are integrated.

## Configuration

Behavior is controlled via dataclasses in each module (e.g. `SignalEngineConfig`, `FeatureConfig`, `TrainConfig`, `FusionConfig`, `LiveConfig`). Adjust weights, horizons, edge thresholds, and indicator parameters in code or by extending CLI flags.

Default fusion weights: **55% rule / 45% ML**. Minimum edge: **3%**, minimum confidence: **0.55**.

## Limitations

- Snapshots are point-in-time; backtests and ML training need enough historical files for your chosen horizon.
- Binance endpoints may be blocked in some environments; Coinbase fallbacks apply.
- Live runner invokes the collector as a subprocess; ensure the working directory is the repo root.
- `live_runner.py` still accepts a manual `--market-implied-prob`; use `examples/run_kalshi_scan.py` for live multi-contract Kalshi scanning.
- Kalshi contract strikes may not match rule-engine ±0.5% bands or ML ±1% labels; the ranker emits warnings when semantics diverge.

## License

Add your license here.

### BTC / 15 research archive · v1

[Capture and replay guide](.agent/evidence/btc15-capture-replay/README.md). The independent CLI is disabled by default. No trial has started. The December P1 result remains below both thresholds.

### BTC / 15 observation indicators

Run `python3 kxbtc15m_indicators.py "$PRIVATE_ARCHIVE" --as-of "$UTC_CUTOFF"` on a stopped v1 archive. The [indicator guide](.agent/evidence/btc15-repricing-distance/README.md) explains the signed 60-second gap, both distance estimates and missing values. No trading recommendation is produced.

### BTC / 15 optional market context

The [offline market context guide](.agent/evidence/btc15-market-context/README.md) covers closing averages, taker flow, book liquidity and anchored Coinbase VWAP. The existing indicator CLI and live services are unchanged.

### BTC / 15 Signal Research

The [read-only dashboard](.agent/evidence/btc15-signal-panel/README.md) is opt-in on the loopback collector. It aligns BTC, target, anchored VWAP, YES midpoint, model probability and 60-second divergence. No capture or order actions are available from the panel.

### BTC / 15 locked paper validation

The [registration and scoring guide](.agent/evidence/btc15-locked-validation/README.md) describes the offline A–D comparison, dated splits, input hashes, fee requirements and uncertainty. The supplied example is synthetic. No trial or trading process starts automatically.
