# Progress

## December 31 · BTC15 gzip-6 spool, 1s ring buffer & sustained WS v2 collector (#92)

Merged PR #91 (`8846530`). Added opt-in **gzip-6 closed-segment compression** with bomb cap and dual `sha256`/`uncompressed_sha256` manifest verification (`kxbtc15m_spool.py`), causal **1-second downsampled snapshot ring buffer** (`_history_1s`, forced invalidations, `evict_ticker`) (`kxbtc15m_ws_recorder.py`), and the sustained read-only **WS v2 collector** (`scripts/verdant/btc15_ws_collector.py`) with slot rotation, exponential reconnect backoff, `connection_reset` markers, serialized async SSD archival, and `compress_closed=True`. Live 60s smoke processed **70,582 frames (~1,176/sec)** with **0 gaps, 0 resets, 0 rejected frames, 8 `.jsonl.gz` segments (60.61 MB → 5.05 MB, 11.99×, 71.6 B/event, `spool_ok: true`)**. All adversarial review findings fixed. No LaunchAgent installed; live `stage4-87c6343`, paper clocks, `#65`, and `approved_for_execution: false` remain untouched.

[Gzip collector evidence](.agent/evidence/btc15-verdant-pipeline/ws-gzip-collector-20261231.md)

## December 31 · BTC15 live read-only WS v2 pilot (#90)

Ran bounded live read-only Kalshi WS v2 pilots against `orderbook_delta` + `ticker` (zero `fill`/private channels, `approved_for_execution: false`). Fixed 4 live defects: `_sign_path("/trade-api/ws/v2")` double-prefix HTTP 401 (`kalshi_client.py`), `yes_dollars_fp`/`no_dollars_fp` + empty-book snapshots + ms `ts_ms` (`kxbtc15m_ws_recorder.py`), $O(N^2)$ active-segment re-scan via O(1) `_tail_max_sequence` + pre-validated `append_records_batch` (`kxbtc15m_spool.py`), and batched async writer (`scripts/verdant/btc15_ws_pilot.py`). Mid-slot Run 5 processed **43,852 frames (730.4 frames/sec)** in 60.0s with **0 gaps, 0 resets, 0 rejected frames, 5 SHA-256-verified closed segments**, `YES $0.680 / NO $0.330` live fillability, **~54.3 GB/day uncompressed → ~4.50 GB/day gzip-6 (12.06×)** (near-expiry Run 4: **321 MB/day gzip-6**). Adversarial review findings fixed. Live `stage4-87c6343` monitor, paper clocks, `#65`, and other LaunchAgents remain untouched.

[WS v2 pilot evidence](.agent/evidence/btc15-verdant-pipeline/ws-pilot-20261231.md)

## December 31 · BTC15 Verdant pipeline Stage 5 (#88) + live `stage4-87c6343` rollout

All 5 stages of the BTC15 Verdant collection pipeline are now built. Live `com.verdant.btc-kalshi.kxbtc15m-monitor` rolled forward atomically to `stage4-87c6343` (`stage1-f33d639` preserved for rollback) and now receives verified `cf_benchmarks` BRTI (`index_status: "verified"`). Stage 5 adds the versioned causal context feed (`kxbtc15m_context_feed.py`) with normalized leakage exclusion, completed-bar checks, separate BTC15 verified outcome join, purged time-and-contract splits, train-only IEEE-754-safe scaling, reduced-feed benchmarking, and offline CLI (`scripts/verdant/btc15_context_check.py`), preserving the 24-hour workflow untouched. Full suite passed (335 tests). Live execution remains denied.

[Stage 5 evidence](.agent/evidence/btc15-verdant-pipeline/stage5-README.md)

## December 30 · BTC15 `signed_brti` fix + Verdant pipeline Stage 4 (#86)

Fixed `signed_brti(..., request_id="BRTI")` so Kalshi's live signed `/cfbenchmarks/values?id=BRTI` response (which omits echoed `id: "BRTI"`) parses verified 1s observations while preserving all conflict/freshness/avg_60s guards across `data`, `body`, and `row`. Added the read-only sequenced Kalshi WebSocket v2 order-book recorder (`kxbtc15m_ws_recorder.py`) writing into the Stage 3 UTC-partitioned spool with exact `tapered_deci_cent` math, strict sequence-gap/reset/stale-snapshot invalidation, and 1-second fillability VWAP reconstruction, plus offline CLI (`scripts/verdant/btc15_ws_recorder.py`). Full suite passed (331 tests). Live services, `#65` trial, paper clocks, and live-execution denial remain untouched.

[Stage 4 evidence](.agent/evidence/btc15-verdant-pipeline/stage4-README.md)

## December 30 · BTC15 Verdant pipeline Stage 3 + live schema diagnostic (#84)

Priority 1 live HTTP 200 diagnostic confirmed REST `/markets` carries no `quote_time` (only slot-open `updated_time`), while signed `/cfbenchmarks/values?id=BRTI` returns 3,600 fresh 1s samples rejected solely because Kalshi omits echoed `id: "BRTI"`. Approved Stage 3 adds the local UTC-partitioned append-only spool (`kxbtc15m_spool.py`) with persistent cross-process monotonic sequence, atomic segment close, SHA-256 manifests, low-disk/backpressure pauses, hash-verified SSD archival, and `kxbtc15m_tick_reader`-compatible export, plus CLI (`scripts/verdant/btc15_spool.py`). Full suite passed (326 tests). Live Stage 1 monitor, other LaunchAgents, `#65` trial, paper clocks, and live-execution denial remain untouched.

[Live diagnostic](.agent/evidence/btc15-verdant-pipeline/live-schema-diagnostic-20261230.md) · [Stage 3 evidence](.agent/evidence/btc15-verdant-pipeline/stage3-README.md)

## December 30 · BTC15 Verdant pipeline Stage 2 for #82

Approved Stage 2 adds the read-only finalized-page settlement adapter (`kxbtc15m_settlement_adapter.py`), incremental per-contract settlement store with late-correction history, good-generation preservation, and independent stale/failed status reporting (`kxbtc15m_settlement_store.py`), plus offline CLI (`scripts/verdant/btc15_settlement_sync.py`). Reuses merged `kxbtc15m_evidence`, `kxbtc15m_label_history`, and `kxbtc15m_tick_reader`. Full suite passed (321 tests). Live Stage 1 monitor, other LaunchAgents, `#65` trial, paper clocks, and live-execution denial remain untouched. Stages 3–5 remain awaiting approval.

[Stage 2 evidence](.agent/evidence/btc15-verdant-pipeline/stage2-README.md)

## December 30 · BTC15 Verdant pipeline Stage 1 for #80

Approved Stage 1 adds strict market-evidence validation (`kxbtc15m_market_evidence.py`), pre-filter decision traceability with deterministic tick deduplication and monotonic sidecar logging (`kxbtc15m_trace.py`, `kxbtc15m_decision_engine.py`, `kxbtc15m_monitor.py`), an isolated read-only pinned paper release builder/verifier/rollback tool (`scripts/verdant/btc15_release.py`), a SHA-256 inventory of the deployed `0dcd63f` checkout, and the macOS bash 3.2 `set -u` fix in `scripts/verdant/weekly_retrain.sh`. Full suite passed (314 tests). Existing LaunchAgents, `#65` trial, paper clocks, and live-execution denial remain untouched; deployment requires separate authorization. Stages 2–5 remain awaiting approval.

[Evidence](.agent/evidence/btc15-verdant-pipeline/README.md) · [Deployment proposal](docs/plans/BTC15_VERDANT_STAGE1_DEPLOYMENT_PROPOSAL.md)

## December 14 · BTC / 15 input integrity for #53

The approved first milestone adds strict quote, BRTI and consumer validation. Offline checks reproduce the original defects and verify corrected behavior. The existing feed may provide no usable quote timestamp. Keep activation and collection on hold pending independent feed evidence. Research PRs 2–6 remain proposals. The terminal tracker, both clocks, hourly scanner and current observer continue independently.

[Validation and rollback](.agent/evidence/btc15-signal-integrity/README.md)

## December 13 · BTC / 15 forward experiment for #51

Connected Paper results now compares Original momentum, 3–8 minutes left and Signal-price cap. The read-only view includes coverage, freshness, signals, fills, missed attempts, outcomes and separate realized net curves. The tracker and benchmark remain available alongside the experiment.

[Validation and rollback](docs/evidence/btc15-forward-results/README.md)

## December 12 · BTC / 15 automated paper tracker for #49

The online loopback server tracks qualifying KXBTC15M paper signals and reconciles finalized markets. Connected Paper results displays fills, exposure status, modeled costs and confirmed net history. Original daily clocks and live-trading restrictions remain unchanged.

[Validation and rollback](docs/evidence/btc15-paper-tracker/README.md)

## December 12 · BTC / 15 historical depth for #47

Replay can open completed local capture windows and display clock-limited ladders and liquidity maps. Connected retains the current contract's depth in browser memory. Paper results chart explicit closed outcomes and preserve Demo and benchmark separation. The capture trial stays closed.

[Evidence and rollback](docs/evidence/btc15-depth-replay/README.md)

## December 12 · Market feeds for #45

BTC / 15 now overlays the paper context on completed BTC-USD candles and shows a public trade tape and Kalshi bid depth. The local monitor remains the only decision source. The terminal samples public endpoints while connected. The earlier coverage trial remains closed and live execution remains denied.

[Evidence and rollback](docs/evidence/btc15-market-feeds/README.md)


## December 12 · BTC / 15 integration for #43

The terminal reads current KXBTC15M paper decisions from the existing monitor, charts recorded settlement samples, and imports monitor ticks or exports in Replay. The collector keeps running independently. The local adapter has no trade prints or one-minute candles. Live execution remains denied.

[Launch instructions](terminal/README.md) · [Validation and rollback](docs/evidence/btc15-terminal/README.md)

## December 9 · forward paper cohort closed

Both frozen rules missed the $1-per-market objective. Of 672 scheduled windows, 604 had usable verified quotes. Distance reached $1 net in 179 windows and lost $138.17 on closed positions. Distance plus velocity reached it in 159 and lost $52.23 on closed positions. Sixty-eight windows lacked usable observations. Final scoring preserved the original window and both paper clocks (day 23). Live execution remains denied.

[Captain packet](.agent/evidence/kxbtc15m-forward/CAPTAIN_PACKET.md)

## Historical status (2026-12-02)

- Sprint #37 completed the frozen paper evaluation. Over 480 scheduled holdout windows the distance and velocity rules reached $1 net in 158 and 141 windows. Both lost money on modeled early exits.
- Phase A results depend on return definition. The per-tick diagnostic failed; the grouped after-cost settlement replay passed over 828 contracts and eleven labeled days. Forward confirmation is outstanding. Live execution remains denied.
- Both paper clocks were day 16 on December 2. Continue the hourly 30-day/OOS review. Carry weekly retrain #4, Compass and Sellbird separately.
- [Captain packet](.agent/evidence/kxbtc15m-distance-velocity/SUMMARY.md)

## Historical status (2026-11-16)

- KXBTC15M verified index + labels: **shipped** (PRs #32–#35)
- CF BRTI edge ticks accruing (`cf_benchmarks`)
- Phase A **attempt** recorded: dual floor **FAIL** (edge days 1/14; labels met)
- Live execution: **DENIED**

## Dual floor

| Floor | Required | Observed |
|---|---:|---:|
| Edge-eligible calendar days | 14 | 1 |
| Settled labels | 50 | ≥10k |

Evidence: `.agent/evidence/kxbtc15m-phase-a-attempt-20261116/`

## Standing next steps (do not bury)

- [x] Accrue ≥14 verified edge days and re-run Phase A (#37)
- [ ] Hourly `paper_buy_no_v1` → 30d / OOS
- [ ] Keep live money denied
- [ ] Sellbird train + ≤50 outbound from `docs/promotion/`
- [ ] Compass `experiment.json` when available
- [ ] Future plan before any live order client

## December 10 · depth capture trial

P1 of issue #41 registers 192 quarter-hours to measure verified index/book coverage and usable bilateral depth. The 48-hour verdict is due December 12. See TESTING.md for scoring and rollback.

## December 12 · P1 capture verdict

P1 missed the coverage and bilateral-depth gates. It covered 175 of 192 windows and found bilateral depth in 7,544 of 8,066 paired samples. Eight missing windows contained expired-contract observations; nine overlapped host sleep. The original monitor is restored and producing verified ticks. P2 remains pending. [Captain packet](.agent/evidence/kxbtc15m-depth/CAPTAIN_PACKET.md)

### 2026-12-14 · BTC / 15 PR 2
PR 1 merged at 0400039. Captain approved #55. Added opt-in capture, replay, offline protocol tests and coverage reporting. Historical P1 still failed at 175/192 windows and 7,544/8,066 bilateral pairs. Live compatibility, host wakefulness and a fresh P1 remain pending.

### 2026-12-14 · BTC / 15 PR 3
PR 2 merged at 42b9007. Captain approved PR 3. Issue #57 adds offline probability divergence and volatility-adjusted target distance. Predictive value, a new P1 trial, closing-average accounting and deployment remain pending.

### 2026-12-14 · BTC / 15 PR 4
PR 3 merged at 944158c. Captain approved #59. Four offline context features are independently switchable. Verified settlement grids, continuous trade coverage, benchmark access and predictive performance remain unproven. No trial started.

### 2026-12-14 · BTC / 15 PR 5
PR 4 merged at de38544. Captain approved #61. Added the opt-in loopback dashboard, coverage and timing states, aligned charts and reported comparisons. No production activation, trial or PR 6 scoring. [Evidence](.agent/evidence/btc15-signal-panel/README.md).

### 2026-12-14 · BTC / 15 PR 6
PR 5 merged at 2bb716f. Captain approved #63. Implemented and exercised the offline registration, scoring and paper comparison on synthetic journals. No non-fixture trial, production activation or change to prior gates. P1 and independent eligibility diagnostics remain outstanding. [Validation record](.agent/evidence/btc15-locked-validation/README.md).

- #66 adds the opt-in timed paper decision display to the local Connected terminal. Revert the feature commit to remove it. No collector or data changes.

## BTC15 label integrity #68
Stage 1 introduces bounded reads and logical quarantine for offline use. Legacy consumers remain strict. No deployed changes. Roll back each stage in reverse order.

Stage 2 adds offline SQLite settlement history and generation-specific matches. The existing hourly Parquet cache lacks the required receipt and revision history. The shadow store is separate and uses injected pages only.

Stage 3 adds an offline comparison with atomic publication, freshness and independent per-root reporting. See [operator handoff](docs/evidence/btc15-label-integrity/README.md). Separate deployment approval remains required.
