# Decisions

Record architectural and process decisions here (ADR style).

## Template

### ADR-XXX: Title

- **Status:** Proposed | Accepted | Superseded | Deprecated
- **Date:**
- **Context:**
- **Decision:**
- **Consequences:**

### ADR-015 · Verify the book and benchmark together (#53)

Accepted December 13, 2026 for paper research. A missing NO ask in the fixture turned a 7¢ edge into 13¢ when the engine complemented the YES ask. A strike also passed as independent index data. This decision supersedes the source-name shortcut in ADR-008/009 for new evidence.

A single KXBTC15M snapshot must prove its ticker, explicit window, quote time, receipt, opposing bid and bilateral size. Derive each missing ask from the opposing bid, preserving the observed versus derived distinction. Reject conflicting sides, zero or negative spreads and missing times. Later depth companions cannot establish an earlier price.

Only an authenticated current BRTI value with a matching instrument, timestamp and receipt qualifies as independent index evidence. Ignore target and payout fields. Keep diagnostic calculations isolated from production eligibility. The monitor and Python consumers validate the report at its original cutoff. Repeated observations count once and conflicting values for the same identity are excluded. Previously frozen studies keep their original definitions. No deployment, trading permission, clock change or new trial.

### ADR-014 · Observe forward research through published exports

December 13, 2026 · #51

The independent observer publishes three overlapping paper strategies. Keep them separate from the terminal's ledger and from one another. The loopback collector reads a single seven-day run, reconciles its summary and CSV records, then returns a bounded projection through a GET route. The browser never selects files. No observer credentials, SQLite access or schedule changes are required.

The two files can change independently. Read the summary on both sides of the trade read and verify each strategy's counts and after-fee results. Retry one inconsistent read, then warn and date any previously verified snapshot. Reject ambiguous selection. Closed fills alone drive the chart and rates. An entry that missed the cap may share a settlement with a filled position.

### ADR-013 · Forward paper positions and public settlement

December 12, 2026 · #49

Track qualifying fresh monitor signals while the loopback server runs. Reuse the KXBTC15M candidate thresholds and record at most one depth-constrained attempt per ticker and closing window. The new simulation uses the actual opposing bid, whole displayed quantity up to five, reported fees and modeled slippage. Results are independent of the daily simulator and its mark-to-mid figures.

Persist entries and settlement confirmations in a private SQLite ledger. The local labels were stale during review. Resolve only with matching finalized public markets, and retry missing evidence. Keep the public API read-only and isolate the browser’s Demo and Replay data. Disabling the worker leaves previously recorded history intact.

### ADR-012 · Local depth and paper evidence

December 12, 2026 · #47

Use the existing loopback reader for completed capture windows. Join version-one sidecars to explicitly paper-only reports and bound depth by receipt time. Reuse the file Replay clock and label these records as imported. Compute paper history from explicit closed outcomes only. This keeps public feed polling, recorded depth, demonstration data and historical benchmark aggregates separate. The terminal adds no scheduled collection or execution path.

### ADR-011 · Public data for the local terminal

Accepted December 12, 2026 for #45. Fetch Coinbase BTC-USD candles and prints and Kalshi trade and book snapshots from the loopback server only on request. Derive the Kalshi ticker from the active paper report. No user-specified URL, execution endpoint, scheduled capture or credentials. Use an in-memory cache and expose provider failures separately from paper decisions. The tape is sampled and book age is local receipt age. The earlier depth trial remains closed. Set `BTC15_OFFLINE=1` for file-only operation.

### ADR-010 · Read paper monitor files locally

Accepted December 12, 2026 for #43. Keep BTC / 15 under `terminal/`. Its Express server binds to loopback for local collection, selects the active UTC window, and validates and normalizes the existing monitor envelopes. This avoids a second network service. The separate optional HTTPS proxy retains its original restrictions. Missing one-minute candles or trades remain unavailable. The terminal owns no strategy, execution, or paper state.

### ADR-009: KXBTC15M real-market validation provenance + floors

- **Status:** Accepted
- **Date:** 2026-11-14
- **Context:** Reassessment after #22/#25/#26; monitor shell crash; mislabeled
  `--settlement-index` as `kalshi_api`; fixtures counted as edge.
- **Decision:**
  1. Fix monitor wrapper for bash 3.2 `set -u` empty-array failure.
  2. Index cascade: operator → file drop → Kalshi fields → spot/snapshot → unavailable.
  3. Live edge evidence only for `kalshi_api` / `cf_benchmarks`; fixture gated.
  4. Split `mapping_confidence` vs `forecast_confidence`; gate trades on forecast.
  5. Dual floor for non-fixture Phase A attempt: ≥14 edge days and ≥50 labels.
  6. Live money remains denied.
- **Consequences:** Host monitor produces ticks; readiness claims require honest
  provenance and sample floors.

### ADR-008: KXBTC15M live-readiness paper pipeline (no live money)

- **Status:** Accepted
- **Date:** 2026-11-14
- **Context:** Captain approved `kxbtc15m-live-readiness` (#24) after the
  live-trading checklist. Need continuous jobs without enabling live orders or
  burying hourly/`Sellbird` backlog.
- **Decision:**
  1. Monitor via launchd **StartInterval 15s** + `--once` (not KeepAlive).
  2. Daily `paper_kxbtc15m_v1` tick at **23:50** local (after hourly 23:45).
  3. Dual-mode evidence: spot-proxy allowed for continuity; edge-counting requires
     `kalshi_api` / `cf_benchmarks` (fixtures hermetic-only).
  4. Wire both jobs into `ensure_verdant_jobs.sh`; hard-separate state dirs.
  5. Live money and `approved_for_execution` remain denied.
- **Consequences:** Operators can accumulate 15m paper evidence in parallel with
  hourly paper. A future plan is still required for any order client.

### ADR-007: Dedicated KXBTC15M 15-minute decision engine (paper-only)

- **Status:** Accepted
- **Date:** 2026-11-14
- **Context:** ChatGPT assessment + Captain approval of `kxbtc15m-decision-engine`
  (#21). Hourly `KXBTCD` stack cannot score Kalshi 15-minute target markets;
  `paper_buy_no_v1` continuity must not be reset.
- **Decision:**
  1. Add first-class `KXBTC15M` series discovery (`DEFAULT_BTC_SERIES_TICKERS` +
     `fetch_kxbtc15m_markets`).
  2. Ship settlement-aligned probability + fee-aware edge modules
     (`kxbtc15m_settlement_model`, `kxbtc15m_decision_engine`) with fail-closed
     NO TRADE when index/target/quotes/time are missing.
  3. Monitor loop defaults to 10s polls (clamped 5–15s); writes
     `live_outputs/kxbtc15m/` only.
  4. Separate paper strategy `paper_kxbtc15m_v1` with its own state dir
     (`.agent/evidence/execution-gate-evidence/paper-kxbtc15m/`); refuse shared
     `paper/` dir used by `paper_buy_no_v1`.
  5. `approved_for_execution` remains false; no order placement paths.
- **Consequences:** Research-stage 15m decisions are possible without disturbing
  hourly paper continuity. Live money still DENIED pending a future Captain plan.

### ADR-006: BTC exchange-netflow provider (AHF-P03)

- **Status:** Accepted
- **Date:** 2026-10-05
- **Context:** NorthStar On-Chain / AI Hedge Fund track (OVA-64). Snapshot schema
  already stubbed `exchange_inflow_btc` / `exchange_outflow_btc` but never filled.
- **Decision:**
  1. Add `exchange_flow_provider.py` with `file` fixture and optional
     `glassnode` live path (`GLASSNODE_API_KEY` Captain-local).
  2. Env `COMPASS_EXCHANGE_FLOW_PROVIDER` (`file`|`glassnode`|`off`); default
     `off` unless Glassnode key present.
  3. Persist provenance fields on `on_chain_data`; enhance
     `compute_onchain_signal` and feature `exchange_netflow_btc`.
- **Consequences:** Hermetic tests use fixtures; production stays None without
  key/fixture. Recommendations-only product unchanged.

### ADR-005: BUY NO minimum OTM floor + offline snapshot cache (no-calibration postfix)

- **Status:** Accepted
- **Date:** 2026-10-02
- **Context:** After ADR-002 ITM BUY NO fix, near-ATM BUY NO (`0 ≤ dist < 0.5%`) still concentrates risk. Captain approved postfix plan without waiting for calibrator fit. Offline staging lacked snapshot continuity when Verdant was unplugged.
- **Decision:**
  1. `FairValueConfig.min_buy_no_otm_pct = 0.005` — BUY NO only when YES OTM ∈ [0.5%, max_buy_no_strike_distance_pct].
  2. Extend ADR-003 local staging to pull/push **snapshots** (bounded by `BTC_KALSHI_SNAPSHOT_CACHE_DAYS`, default 21); snapshot daemon writes local when remote offline if model cache present.
  3. Replay Sep 13–Oct 2 via `settlement_sep13_oct2_replay.sh` / `--until` **eval-only** (`SETTLEMENT_FIT_ENABLE=0`).
- **Consequences:** Tighter BUY NO band; offline laptop can continue snapshot collection; calibrator fit still Captain-gated.

### ADR-004: Settlement eval and calibrator fit run in separate processes

- **Status:** Accepted
- **Date:** 2026-09-13
- **Context:** Weekly retrain OOM’d when `kalshi_settlement_eval.py --fit-calibration` loaded all scan JSON twice and fetched Kalshi outcomes once per row (~35k) in the same process as ML retrain. NorthStar cloud agent (PR #5 / issue #4) implemented the fix.
- **Decision:**
  1. Persist a labeled settlement cache (unique-ticker outcomes + batched scan load) via `settlement_label_store.py`.
  2. CLI modes `eval` / `fit` / `refresh-cache` are mutually exclusive in one process.
  3. `weekly_retrain.sh` runs eval then optional fit as two Python processes; `SETTLEMENT_FIT_ENABLE` defaults to `0` until the Aug 28+ 12% gate passes.
- **Consequences:** Retrain survives large scan histories; calibrator updates are explicit. Operators use `settlement_aug28_window.sh` for post-guard checks.

### ADR-003: Local laptop staging when Verdant drive offline

- **Status:** Accepted
- **Date:** 2026-08-28
- **Context:** Hourly scans run on a laptop; `/Volumes/Verdant_AI` may be unplugged at scheduled times. Prior `env.sh` hard-exited when unmounted, losing scan slots.
- **Decision:**
  - Local staging root: `~/.local/share/verdant-btc-kalshi` (`BTC_KALSHI_LOCAL_ROOT`)
  - When remote mounted: scan to Verdant; `rsync` models → local cache; push any pending local scans
  - When remote offline: scan to local staging if model cache exists; push on reconnect
  - `com.verdant.btc-kalshi.sync-staging` LaunchAgent runs every 10 min + at login
  - Snapshot daemon: when remote offline **and** model cache present, write snapshots to local staging and push on reconnect (ADR-005); otherwise skip carefully
- **Consequences:** No lost scan intervals on laptop; models must be pulled at least once while drive connected. Weekly retrain still requires Verdant mounted. Snapshot continuity available offline after first pull.

### ADR-002: BUY YES strike-distance and max-model-YES guards

- **Status:** Accepted (revised 2026-08-28)
- **Date:** 2026-08-19
- **Context:** Two-week validation showed 538 settled actionable pairs but raw calibration gap 0.99. Paper trial at `min_confidence=0.48` flooded BUY YES on far-OTM strikes with model YES ~96% that settled YES ~0.6% of the time. Symmetric `max_buy_no_model_probability` blocked **all** BUY NO when model NO was ~0.99 on far-above strikes (expected behavior).
- **Decision:** Keep paper `min_confidence=0.48` with asymmetric guards in `FairValueConfig`:
  - `max_buy_yes_model_probability=0.85` — blocks overconfident far-OTM BUY YES
  - `max_buy_yes_strike_distance_pct=0.02` (2% OTM)
  - `max_buy_no_strike_distance_pct=0.02` with `min_buy_no_otm_pct=0.005` (ADR-005) — BUY NO only when YES is **OTM within 0.5%–2%** (never ITM or sub-floor ATM)
  - **No** `max_buy_no_model_probability` cap (removed 2026-08-28)
- **Consequences:** BUY YES flood remains blocked; BUY NO no longer bets against ITM YES or near-ATM noise. Phase 3 default cuts remain deferred until actionable raw gap &lt;12%.

### ADR-001: Kalshi hourly confidence guards — paper trial + soft-land

- **Status:** Accepted
- **Date:** 2026-08-05
- **Context:** Hourly scans were 100% NO TRADE because `compute_confidence()` multiplied raw `mapping_confidence` (~0.75), structurally capping scores ~0.47–0.53 below `min_confidence=0.65`. Prior trial at 0.55 would still unlock 0%. Actionable settlement calibration gap gate (&lt;12%) cannot be measured until some BUY YES/NO rows exist.
- **Decision:**
  1. Soft-land mapping in `compute_confidence()` via `0.85 + 0.15 * mapping_confidence`.
  2. Run paper-only Phase 1 with `--min-confidence 0.48` (keep `min_edge=0.10`) via `hourly_scan.sh`, waiving the calibration gate for paper recommendations only.
  3. Defer changing `FairValueConfig` / CLI defaults from 0.65 until actionable calibration gap &lt;12% over 2+ weeks.
- **Consequences:** Paper scans can emit BUY YES/NO for review. Production code defaults stay conservative. Rollback = remove paper flags from `hourly_scan.sh` and/or revert soft-land commit.

## ADR: Verified CF BRTI via Kalshi passthrough (2026-11-16)

- **Status:** Accepted
- **Context:** Dual-floor Phase A needs edge-eligible ticks; open market payloads lack live BRTI; spot proxy must not be mislabeled.
- **Decision:** Sign Kalshi Trade API requests; fetch `GET /cfbenchmarks/values?id=BRTI`; label `cf_benchmarks`; soft-fail to spot cascade without creds. Harvest public finalized `expiration_value` for labels independently.
- **Consequences:** Label floor can clear immediately; edge days require Captain-installed API key + CF entitlement. No live orders.

### 2026-12-14 · #55
Keep the BTC15 archive isolated from every running observer. Use signed read-only market data and causal UTC replay. Count only verified index receipts followed within five seconds by a book in the same uninterrupted session. Require separate Captain authorization for a fresh 48-hour trial.

### 2026-12-14 · #57
Use backward receipt matching at two cutoffs for observation-only repricing. Retain the BTC-only settlement model and compare normalized distances at 55% and trailing realized volatility. No model training, trade direction, live collection or changes to decision inputs.

### 2026-12-14 · #59
Treat a missing print or grid observation as unknown. Require timestamped supplemental evidence for inputs the v1 journal cannot establish. Only unrounded equal-weight grids are supported. Keep signed taker flow, displayed depth and Coinbase spot distinct. No trader attribution or order actions.

### 2026-12-14 · #61
Keep research off by default. Read one server-selected file with bounded size and a projected response. Match ticker, target, UTC window and cutoff on every render. Exclude future outcomes. Report missing input explicitly. Never use the observer ledger, tracker, bounded display tape or browser as a source of research features.

### 2026-12-14 · #63
Freeze the primary five-minute D minus C Brier test before observing outcomes. Require independently retained registration hashes, disjoint chronological phases, receipt-aware final labels, whole-day resampling and common eligible contracts. Keep exploratory paper scenarios, early exits and next-quote scores separate. No automatic promotion or execution.
