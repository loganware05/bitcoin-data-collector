# Testing

## Test commands

```bash
python3 -m pytest tests/ -q
python3 -m pytest tests/test_kxbtc15m_decision_engine.py tests/test_settlement_eval_cache.py tests/test_fair_value_engine.py -q
python3 kalshi_settlement_eval.py --help
python3 kxbtc15m_decision_engine.py --fixture tests/fixtures/kxbtc15m/market_pack.json
python3 kxbtc15m_ml.py --labels tests/fixtures/kxbtc15m/settlement_labels.json
bash -n scripts/verdant/weekly_retrain.sh
bash -n scripts/verdant/settlement_aug28_window.sh
bash -n scripts/verdant/settlement_aug28_actionable.sh
bash -n scripts/verdant/settlement_sep13_oct2_replay.sh
bash -n scripts/verdant/verdant_staging.sh
./scripts/verdant/sync_verdant_staging.sh --check
./scripts/verdant/ensure_hourly_scan_schedule.sh --check
```

## Unit tests

- Confidence / fair-value / orderbook guards (`tests/test_fair_value_engine.py`) including BUY NO OTM floor 0.5%
- Probability calibrator slices
- Settlement label cache, `--since`/`--until` filter, eval/fit mode separation (`tests/test_settlement_eval_cache.py`)

## Integration tests

- Verdant path helpers / pipeline preflight (`tests/test_verdant_pipeline.py`)

## End-to-end / manual — Sep 13–Oct 2 postfix replay

1. Mount Verdant (`/Volumes/Verdant_AI/btc_kalshi`).
2. `./scripts/verdant/sync_verdant_staging.sh --pull` (models + recent snapshots).
3. `./scripts/verdant/settlement_sep13_oct2_replay.sh`
4. Copy report into `.agent/evidence/postfix-buy-no-calibration/`
5. Keep `SETTLEMENT_FIT_ENABLE=0` unless Captain enables fit after gate_pass.

## Manual checks — offline staging (ADR-003/005)

1. With drive connected: `./scripts/verdant/sync_verdant_staging.sh --pull` → `Local model cache: OK` and `Local snapshot cache: OK`
2. Unplug drive (or simulate): `BTC_KALSHI_REMOTE_ROOT=/nonexistent ./scripts/verdant/hourly_scan.sh` → scan writes to `~/.local/share/verdant-btc-kalshi/hourly_outputs/`
3. Offline snapshots: `BTC_KALSHI_REMOTE_ROOT=/nonexistent ./scripts/verdant/snapshot_daemon.sh` → writes under local `snapshots/` when model cache present
4. Reconnect drive: `./scripts/verdant/sync_verdant_staging.sh` → pending scans/snapshots appear on Verdant

## KXBTC15M (paper-only)

```bash
python3 -m pytest tests/test_kxbtc15m_decision_engine.py tests/test_kxbtc15m_live_readiness.py tests/test_kxbtc15m_real_market_validation.py -q
# Fixture decision + ML calibration evidence
python3 kxbtc15m_decision_engine.py --fixture tests/fixtures/kxbtc15m/market_pack.json \
  --out .agent/evidence/kxbtc15m-decision-engine/wave-a/decision_report.json
python3 kxbtc15m_ml.py --labels tests/fixtures/kxbtc15m/settlement_labels.json \
  --out .agent/evidence/kxbtc15m-decision-engine/wave-d/train_eval.json
# Live-readiness jobs (read-only / simulated fills)
./scripts/verdant/kxbtc15m_monitor.sh
./scripts/execution-gate/paper_tick_kxbtc15m_daily.sh
./scripts/execution-gate/phase_a_kxbtc15m.sh
./scripts/verdant/ensure_verdant_jobs.sh --check
# Separate paper tick (never use execution-gate-evidence/paper/)
python3 scripts/execution-gate/phase_b_kxbtc15m_paper_tick.py \
  --decision-dir live_outputs/kxbtc15m \
  --state-dir .agent/evidence/execution-gate-evidence/paper-kxbtc15m
```

## Evidence location

`.agent/evidence/btc15-verdant-pipeline/`, `.agent/evidence/kxbtc15m-decision-engine/`, `.agent/evidence/postfix-buy-no-calibration/`, `.agent/evidence/settlement-retrain-oom/`, `.agent/evidence/kalshi-predictive-roadmap/`, `.agent/evidence/execution-gate-evidence/`, `.agent/evidence/xrv-pilot-b-paper-continuity/`

## BTC15 Verdant pipeline Stage 1 (#80)

```bash
python3 -m pytest tests/test_btc15_verdant_stage1.py tests/test_btc15_label_history.py -q
bash -n scripts/verdant/weekly_retrain.sh scripts/verdant/kxbtc15m_monitor.sh scripts/verdant/kxbtc15m_labels.sh
python3 scripts/verdant/btc15_release.py smoke
python3 scripts/verdant/btc15_release.py inventory --checkout /Users/loganware/bitcoin-data-collector-kxbtc15m --ref c476e6943a3db2654db291c99a2ac47d85e3b3f2
```

## BTC15 Verdant pipeline Stage 2 (#82)

```bash
python3 -m pytest tests/test_btc15_verdant_stage2.py -q
python3 scripts/verdant/btc15_settlement_sync.py status --state-dir "$PRIVATE_STATE"
python3 scripts/verdant/btc15_settlement_sync.py history --state-dir "$PRIVATE_STATE" --ticker "$TICKER"
```

## BTC15 Verdant pipeline Stage 3 (#84)

```bash
python3 -m pytest tests/test_btc15_verdant_stage3.py -q
python3 scripts/verdant/btc15_spool.py benchmark --records 200
python3 scripts/verdant/btc15_spool.py verify --spool-dir "$PRIVATE_SPOOL"
```

## BTC15 `signed_brti` fix + Stage 4 (#86)

```bash
python3 -m pytest tests/test_btc15_verdant_stage4.py -q
python3 scripts/verdant/btc15_ws_recorder.py replay-check --input "$WS_JSONL" --spool-dir "$PRIVATE_SPOOL"
python3 scripts/verdant/btc15_ws_recorder.py measure-storage --input "$WS_JSONL" --duration-seconds 60
```

## BTC15 Verdant pipeline Stage 5 (#88)

```bash
python3 -m pytest tests/test_btc15_verdant_stage5.py -q
python3 scripts/verdant/btc15_context_check.py check-schedule --now 2026-12-31T00:07:00Z --interval-seconds 900
```

## BTC15 Live Read-Only WS v2 Pilot (#90)

```bash
python3 -m pytest tests/test_btc15_ws_pilot.py tests/test_btc15_verdant_stage3.py tests/test_btc15_verdant_stage4.py -q
# Live bounded read-only pilot (sources ~/.config/kalshi/env quietly; approved_for_execution=false)
set -a && source "$HOME/.config/kalshi/env" && set +a
python3 scripts/verdant/btc15_ws_pilot.py --duration-seconds 60 --spool-dir "$PRIVATE_SPOOL"
```

## BTC15 Gzip-6 Spool, 1s Ring Buffer & Sustained WS v2 Collector (#92)

```bash
python3 -m pytest tests/test_btc15_ws_gzip_collector.py -q
# Bounded live smoke (omit or pass 0 for sustained daemon mode; approved_for_execution=false)
set -a && source "$HOME/.config/kalshi/env" && set +a
python3 scripts/verdant/btc15_ws_collector.py --duration-seconds 60 --spool-dir "$PRIVATE_SPOOL"
```

## Execution-gate harnesses (non-execution)

```bash
# Plumbing demo (not edge evidence)
python3 scripts/execution-gate/phase_a_cpcv_dsr.py \
  --out .agent/evidence/execution-gate-evidence/analysis/phase_a_report.json

# Verdant non-fixture research bar (requires Verdant mount)
python3 scripts/execution-gate/export_verdant_actionable_returns.py \
  --out-csv .agent/evidence/execution-gate-evidence/analysis/verdant_actionable_returns.csv \
  --out-meta .agent/evidence/execution-gate-evidence/analysis/verdant_actionable_returns_meta.json
python3 scripts/execution-gate/phase_a_cpcv_dsr.py \
  --returns .agent/evidence/execution-gate-evidence/analysis/verdant_actionable_returns.csv \
  --data-class verdant_staging \
  --out .agent/evidence/execution-gate-evidence/analysis/phase_a_verdant.json

# Live-forward paper tick (simulated fills only; advances day clock)
python3 scripts/execution-gate/phase_b_live_scan_tick.py \
  --strategy scripts/execution-gate/paper_strategy_v1.json \
  --state-dir .agent/evidence/execution-gate-evidence/paper

# Daily paper tick wrapper + LaunchAgent (local 23:45; prevents calendar-gap resets)
./scripts/execution-gate/paper_tick_daily.sh
./scripts/verdant/ensure_verdant_jobs.sh --check
# Install/reload including paper tick:
# ./scripts/verdant/ensure_verdant_jobs.sh

# Soft-skip path (no clock advance; writes continuity_alert.json)
PAPER_HOURLY_OUTPUTS=/nonexistent \
  BTC_KALSHI_REMOTE_ROOT=/nonexistent \
  BTC_KALSHI_LOCAL_ROOT=/nonexistent-local \
  PAPER_CONTINUITY_ALERT=.agent/evidence/xrv-pilot-b-paper-continuity/soft_skip_continuity_alert.json \
  ./scripts/execution-gate/paper_tick_daily.sh

python3 scripts/execution-gate/phase_c_breaker_stubs.py --drill \
  --out .agent/evidence/execution-gate-evidence/risk-drills/phase_c_drill_post_approval.json

python3 -m pytest tests/test_execution_gate_phase_a.py tests/test_execution_gate_day_clock.py -q
```

These scripts must never enable live orders or set `approved_for_execution: true`.
Phase A must pass on non-fixture data before paper trades count as edge evidence.
Daily LaunchAgent `com.verdant.btc-kalshi.execution-gate-paper-tick` is required for continuous 30d paper.
Evidence packet: `.agent/evidence/xrv-pilot-b-paper-continuity/`.

## Frozen KXBTC15M paper study (#37)

From the study worktree, run the offline fixture suite with
`python3 -m pytest tests/test_kxbtc15m_distance_velocity.py -q`.
To reproduce the evidence using the original frozen input bundle on the Captain's host:

```bash
python3 scripts/research/kxbtc15m_study.py ~/.local/share/northstar-study-37 /tmp/kxbtc15m-study-repeat
```

The bundle contains ticks.gz (one filename, original SHA256 and payload per line),
labels.json (frozen settled outcomes), method.json (locked v7), and v7/ (the
archived 20261123T020331Z run). Recreate the tick bundle with
`python3 scripts/research/freeze_kxbtc15m.py /Volumes/Verdant_AI/btc_kalshi/live_outputs/kxbtc15m /tmp/ticks.gz`.
Compare the source manifest digest and result JSON with the sprint evidence.
The mutable daily label export must match the recorded hash for exact reproduction.

## Prospective paper cohort #39

The protocol and source hashes are in .agent/evidence/kxbtc15m-forward/cohort.json.
After the locked close, run from this worktree using a fresh Captain-local output directory:

```bash
python3 scripts/research/kxbtc15m_forward.py \
  --ticks /Volumes/Verdant_AI/btc_kalshi/live_outputs/kxbtc15m \
  --ticks ~/.local/share/verdant-btc-kalshi/live_outputs/kxbtc15m \
  --labels /Volumes/Verdant_AI/btc_kalshi/live_outputs/kxbtc15m/labels/settled_labels.json \
  --history ~/.local/share/northstar-study-37 \
  --out ~/.local/share/northstar-forward-39/final
```

Confirm the mounted and staged input roots. If Verdant is unavailable, restore access
before declaring windows missing. If the staged label export is fresher, select it
explicitly. Keep the exact label snapshot and per-file hash manifest with the raw
tick archive for repeat runs. The scorer refuses to replace a prior packet. Re-run
into a second directory and compare results.json; supply the frozen labels.json
from the first packet. Report missing label coverage separately and retry settlement
diagnostics on an explicitly dated later snapshot when late labels arrive. The
quote window and primary early-exit results stay locked.

Scheduled scoring is December 9 at 10:30 UTC. Capture the primary verdict, both
stress scenarios, source coverage and settlement diagnostics in a Captain packet.
Report missing windows and open exposures even when profit targets are missed.
Reconcile both existing paper clocks, run pytest and repeat the NorthStar review
on the final diff. Roll back by reverting the research PR. The normal collector
and hourly paper LaunchAgents have independent lifecycles.

### Reproduce the December 9 closeout

The original mounted and staged cohort files were copied to Captain-local storage at close. From this worktree, run:

```bash
packet_root="$HOME/.local/share/northstar-forward-39"
input_root="$packet_root/freeze-dec09"
for snapshot in staged-labels public-finalized-labels; do
  python3 scripts/research/kxbtc15m_forward.py \
    --ticks "$input_root/mounted" --ticks "$input_root/staged" \
    --labels "$input_root/$snapshot.json" \
    --history "$HOME/.local/share/northstar-study-37" \
    --out "$packet_root/reproduction-$snapshot"
done
cmp "$packet_root/final/results.json" "$packet_root/reproduction-staged-labels/results.json"
cmp "$packet_root/final-labeled/results.json" "$packet_root/reproduction-public-finalized-labels/results.json"
```

Each output must be a fresh path. Raw labels and the tick-by-tick manifests stay with the Captain-local packets. The report includes aggregate hashes for verification. The public finalized snapshot was obtained after close with the existing read-only harvester using eight pages. Reproduction uses the frozen export.

The mounted source contained one zero-byte tick, kxbtc15m_tick_20261202T195349Z.json. Its empty-file SHA-256 was e3b0c44298fc1c149afbf4c8996fb92427ae41e4649b934ca495991b7852b855. The original is preserved, and its frozen copy is under freeze-dec09/unreadable. It contributed no observations. The mounted/ and staged/ directories in the reproduction command contain the readable inputs.

## Paper depth shakeout (P1, #41)

Enable KXBTC15M_CAPTURE_DEPTH=1 on the existing one-shot monitor to write
depth_v1 companions alongside its decisions. Inspect both mounted and staging
roots. The trial spans [2026-12-10 06:15, 2026-12-12 06:15) UTC.

```bash
python3 kxbtc15m_depth_health.py --start 2026-12-10T06:15:00+00:00 \
 /Volumes/Verdant_AI/btc_kalshi/live_outputs/kxbtc15m \
 ~/.local/share/verdant-btc-kalshi/live_outputs/kxbtc15m
```

Read the missing completed window list after wake, plus the latest book and
index receipts, p50/p95 gaps and skew. A pair requires a nonempty book response,
verified index, up to five seconds of receipt skew and, when supplied, source
time within 30 seconds of book receipt (one second of tolerated clock lead).
Unknown source age is explicitly retained. Malformed or conflicting companion
files are logically quarantined in the report and excluded without altering raw
evidence. The host must be awake, powered, and connected. An always-on migration
requires separate authorization. At close, verify both storage roots and report
missing windows even if the host slept. Five-contract VWAP reflects displayed
size only. Files store no order credentials. Older decisions remain readable.

On the trial host restore the saved original plist from
~/.local/share/northstar-depth-41/original.plist to the monitor LaunchAgents
path after bootout, then bootstrap that plist and verify fresh baseline ticks.
This removes the capture opt-in; retain the raw evidence. Revert the P1 PR for
code rollback. Other jobs and paper strategy configuration are independent.

## BTC / 15 paper terminal

Use Node 22.13+ and the collector Python environment. The optional browser test needs Python Playwright and Chromium. Set `CHROMIUM_PATH` to an installed Chromium executable when needed.

```sh
npm --prefix terminal ci
npm --prefix terminal run lint
npm --prefix terminal test
npm --prefix terminal audit
npm --prefix terminal run build
python3 terminal/tests/collector_browser.py /tmp/btc15-evidence
python3 terminal/tests/collector_browser.py /tmp/btc15-feeds --feeds
BTC15_OFFLINE=1 npm --prefix terminal test
python3 -m pytest tests/ -q
```

The browser test launches the production server on a temporary loopback port, freezes both clocks, generates Python reports from the market fixture, verifies stale suppression and a fresh update, and exercises mobile, keyboard dismissal, export, Replay and mode changes. It checks input files for changes. The default run keeps the public market route disabled. The `--feeds` run intercepts provider requests in a test-only Node preload, switches charts and venues, verifies both ladders and export contents, and simulates a market outage. Both profiles exercise a synthetic completed depth window with four deliberate gaps, inspect bid bands by keyboard, scrub before the first observation and test closed Demo outcomes and rewind. Only fixture screenshots belong in public evidence.

For the read-only smoke test, run `npm --prefix terminal run collector`. Compare the current UTC contract and a matching report timestamp under `/api/bridge/history` with the monitor file. Check target, reference, probability, bid/ask quotes, fees, edge, decision, reason and source flags. At rollover, expect a waiting state until a valid tick arrives. Stop with Ctrl+C.


With an active report, inspect `/api/bridge/market` and `/api/bridge/health`. Confirm the matching ticker, completed candles, venue-specific prints and depth receipt time. Missing sides and empty feeds may be legitimate. Never count a stale book as current. Confirm that offline mode omits the market route and that Demo and Replay do not request it.

For archive smoke checks, inspect `/api/bridge/archive` for completed UTC opening times, then read `/api/bridge/archive/<window-open-ms>` for one listed window. Confirm that books and reports have the same ticker and that receipts are inside the window. The list is based on candidate filenames. An empty list or missing match can be legitimate. Never publish raw capture data.

### BTC / 15 paper tracker

The terminal suite exercises eligibility, both sides, partial and missed fills, stale and crossed books, settlement conflicts, restart recovery, retry pacing, exposure limits, route methods and storage isolation. The browser test uses a temporary private ledger populated by the worker with fixture-only responses. It verifies the connected table, mobile list, pending and settled rows, net chart and separation from Replay. The offline run must create no database.

For a local smoke check, GET `/api/bridge/status` and `/api/bridge/paper`. The latter should show a recent check even when there are no positions. A disabled tracker omits the route. Verify a public final result against an archived report in memory. Never seed the operator ledger with test positions or report hypothetical profits as realized exchange returns.

### BTC / 15 forward experiment

Run both terminal and browser profiles above. The browser harness generates synthetic observer files in a temporary directory and verifies a cold deep link, keyboard controls, all three strategy cards, the settlement table, filters, paging, 1440 / 390 / 320 px layouts, automatic updates, retry after mismatched files, and separation from the tracker, Demo and Replay. Offline mode must omit the experiment even with an explicit run selected.

For the read-only local smoke check, compare the three summaries in `GET /api/bridge/experiment` with the observer's `status.json` and the attempts with `trades.csv`. Confirm that each result matches its card and that no active market report is required. Use a private test port with an empty `KXBTC15M_OUTPUT_DIR`, `BTC15_PAPER_TRACKER=0` and an explicit `BTC15_EXPERIMENT_DIR` for isolated checks. Never publish the local run or its screenshots.

## KXBTC15M input integrity (#53)

Use Python 3.12 with the collector dependencies, cryptography and pytest. Node 22.13+ runs the shared price fixtures. Use isolated state only. The fixture market has no quote-specific time or size. The CLI should abstain. The fixed-clock qualified tests supply those fields independently.

```sh
python3 -m pytest -q tests/test_kxbtc15m_{quote_integrity,input_integrity,decision_engine,verified_index_labels,real_market_validation,live_readiness}.py
python3 -m pytest tests/ -q
npm --prefix terminal run lint
npm --prefix terminal test
BTC15_OFFLINE=1 npm --prefix terminal test
npm --prefix terminal run build
npm --prefix terminal audit
```

Run both isolated browser profiles in the paper terminal section. Use the documented CHROMIUM_PATH setting if the bundled browser cannot launch. The tests use a temporary state directory and stubbed public responses. Never run daily wrappers against operator data for these checks.

Verify the complete, single omission and double omission examples with the original bid prices and a qualifying timestamped book. At 39% YES expect 54¢/52¢ asks, 6¢ spread, −17¢/+7¢ modeled edges and NO TRADE. Fixture inputs always remain unverified. Verify an equal target and authenticated mock index can qualify, then corrupt the receipt, source or evidence flag. Both downstream consumers must exclude the invalid row. See [the validation record](.agent/evidence/btc15-signal-integrity/README.md).

### BTC15 research
Install requirements.txt and requirements-btc15-research.txt in the test environment. Run `python3 -m pytest tests/test_btc15_research.py -q` for offline capture and replay fixtures. The full suite uses `python3 -m pytest tests/ -q`. No credentials or live trial required.

### BTC15 indicators
Run `python3 -m pytest tests/test_btc15_indicators.py -q` and `python3 -m pytest tests/ -q`. Fixtures build temporary SQLite journals. No sign-in or network feed is required. Check [the frozen timing policy and examples](.agent/evidence/btc15-repricing-distance/README.md) before changing any thresholds.

### BTC15 market context
Run `python3 -m pytest tests/test_btc15_context.py -q` then `python3 -m pytest tests/ -q`. Temporary journals and synthetic evidence exercise [the context contract](.agent/evidence/btc15-market-context/README.md). No account or network access is needed.

### Signal Research
Run the BTC / 15 terminal profiles above, then `python3 terminal/tests/research_browser.py /tmp/btc15-signal-panel` against the production build. Set CHROMIUM_PATH if the bundled browser is incompatible. This uses temporary synthetic inputs, a private loopback port, offline feeds and a disabled tracker. Verify [desktop and narrow evidence](.agent/evidence/btc15-signal-panel/README.md).

### BTC / 15 locked comparison
Run `python3 -m pytest tests/test_btc15_validation.py -q` and `python3 -m pytest tests/ -q`. The integration tests build synthetic journals and labels in temporary directories. Check the [locked validation record](.agent/evidence/btc15-locked-validation/README.md) before interpreting results.

### Timed decision (#66)
Use the terminal and collector browser profiles above. The connected fixture exercises Space and Enter, a current-market YES at 8:00, ask, desktop and mobile layouts and return to the base decision. Verify timed.png and timed-mobile.png. Domain tests cover NO, misses, 3:00, invalid times, stale feeds, contract mismatches and rollover. Offline and replay must omit the switch.

For #66, both 52-test profiles and both production fixture browser profiles passed, along with TypeScript and the production build. NorthStar flagged three existing inline type imports in server/experiment.ts. Arm, Experiment and ExperimentTrade are exported by the domain module and resolve under tsc. No dependency, server permission, recorder or order changes.

## BTC15 label integrity
Run python -m pytest tests/test_btc15_tick_reader.py -q and python -m pytest tests/ -q. The fixture verifies damaged ticks are visible without touching source files. Stage 1 passed 239 tests, including the existing validation and monitor tests.

Stage 2 uses tests/test_btc15_label_history.py. Exercise a real monitor with stub inputs, rolling pages, cutoff boundaries, conflicts, repairs, duplicate roots, staged legacy rows and transaction rollback. No exchange requests.

Run the [offline label checks](docs/evidence/btc15-label-integrity/README.md) before evaluating the shadow report. No live adapter or rollout is included.
