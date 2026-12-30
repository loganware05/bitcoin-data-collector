# Evidence — BTC15 Verdant Pipeline Stage 1 (#80)

- **Date:** 2026-12-30
- **Issue:** #80
- **Branch:** `feature/80-btc15-verdant-stage1`
- **Baseline:** `origin/cursor/kalshi-live-decision-system` @ `c476e6943a3db2654db291c99a2ac47d85e3b3f2`
- **Rollback tag:** `rollback/pre-btc15-verdant-stage1` @ `c476e69`
- **Live execution:** **DENIED** (`approved_for_execution: false`, zero order-placement code)
- **Live LaunchAgents / `#65` trial / paper clocks:** **UNTOUCHED** (separate rollout approval required)

## Summary of Changes

1. **`kxbtc15m_market_evidence.py`** (stdlib-only, adapted from MIT-licensed `kalshi_toolbox/utils/market_evidence.py` in `ryanfrigo/kalshi-ai-trading-bot`):
   - `dollar_units`: exact ten-thousandths integer dollar parsing (`0..10000`), rejecting booleans, NaN/Inf, >4 decimal places, and out-of-range values.
   - `validate_market_reply`: refuses partial/malformed replies, mismatched tickers, missing status, and cross-field conflicts between top-level and nested `market` objects (strict type equality).
   - `validate_cents_and_dollars` & `inspect_quote_evidence`: detects cent/`*_dollars` mismatches, absent one-sided asks, missing bids, locked/crossed books, and conflicting asks with structured `{code, field, detail}` diagnostics.
   - `validate_settlement_payout`: finalized-only binary/scalar payout check rejecting inconsistent `result` vs `settlement_value_dollars`.
2. **`kxbtc15m_trace.py`** (stdlib-only):
   - Pre-filter decision trace schema (`btc15.decision.trace.v1`) preserving instrument, contract/event tickers, strike, event/source/index/receipt timestamps, timestamp precision (never falling back source precision to receipt), bounded clock-corrected receipt (`abs(offset) < 1s`), structured rejection reasons, and deterministic `trace_id` (distinct from edge-verified `observation_id`).
3. **`kxbtc15m_decision_engine.py` & `kxbtc15m_monitor.py`**:
   - Capture raw market events **before** series/quote filtering (including unavailable books, empty API responses, and API outages).
   - Keep canonical `kxbtc15m_tick_*.json` **deterministic** so `kxbtc15m_label_history.py` content-addressable SHA-256 deduplication across `local` and `external` roots remains exact (`versions` count = 1).
   - Append process-local monotonic `sequence`, `monotonic_ns`, and full unbounded pre-filter `capture_events` to `trace_v1/monitor_trace.jsonl` (skipped by `kxbtc15m_tick_reader.scan()`).
   - Cap envelope `capture_events` at 16 entries (with `capture_events_truncated` flag) to stay well under `kxbtc15m_tick_reader.LIMIT` (128 KiB).
   - Preserve default observer, gate calculations, `input_version=1`, and `counts_as_edge_evidence` unchanged.
4. **`scripts/verdant/btc15_release.py`**:
   - Subcommands: `inventory`, `build`, `verify`, `rollback`, `shadow-check`, `smoke`.
   - Stages immutable read-only (`0o444`/`0o555`) isolated paper releases containing only 22 allowlisted modules (verified transitive import closure including `signal_engine.py`), pinned Python + installed package versions in `manifest.json`, forbidden live-order token scan, `O_NOFOLLOW` + root-boundary checks, Python `-I -B` isolated subprocesses with minimal env (no secret/`PYTHONPATH` inheritance), and atomic symlink rollback preserving prior generations.
5. **`scripts/verdant/weekly_retrain.sh`**:
   - Fixed line 44 macOS bash 3.2 `set -u` crash (`"${SINCE_ARGS[@]}"` → `${SINCE_ARGS[@]+"${SINCE_ARGS[@]}"}`).
6. **Inventory & Deployment Proposal**:
   - `stage1-inventory.json`: real SHA-256 inventory of `/Users/loganware/bitcoin-data-collector-kxbtc15m` (`0dcd63f`) vs `c476e69` (13 drifted, 9 missing, 97 dirty files).
   - `docs/plans/BTC15_VERDANT_STAGE1_DEPLOYMENT_PROPOSAL.md`: exact job labels, health probes, stop conditions, and rollback plan (proposal only; separate Captain approval required).

## Validation Results

- Focused suite (`test_btc15_verdant_stage1.py` + `test_btc15_label_history.py`): **42 passed**.
- Full repository suite (`python3 -m pytest tests/ -q`): **314 passed, 1 warning** (existing `pytz` deprecation warning) in 26.51s.
- Shell syntax checks (`bash -n`): `weekly_retrain.sh`, `kxbtc15m_monitor.sh`, `kxbtc15m_labels.sh` all exit `0`.
- Isolated synthetic smoke (`python3 scripts/verdant/btc15_release.py smoke`): **`ok: true`**, verified 22 files in `gen-1` and `gen-2`, ran isolated `-I -B` offline startup tick (`trace_schema: btc15.decision.trace.v1`, `sequence: 1`, `approved_for_execution: false`, `tick_bytes: 3860`), rolled back `current` → `gen-1` preserving `["gen-1", "gen-2"]`.

## Synthetic Benchmark (Local APFS, pre-sidecar tick format)

| Metric | Baseline (no trace) | Stage 1 | Notes |
|---|---:|---:|---|
| Tick payload size | 1,663 B | 3,848 B (3,860 B in isolated smoke) | +2,185 B trace overhead; well under 128 KiB reader limit |
| Est. bytes/day @ 10s poll | ~14.4 MB/day | ~33.2 MB/day | Uncompressed JSON |
| Est. bytes/day @ 20s poll | ~7.2 MB/day | ~16.6 MB/day | Current live monitor cadence |
| Avg write latency (20 writes) | — | 1.58 ms | `atomic_json` temp + `fsync` + `os.replace` |
| Scan wall time (synthetic) | — | 0.14 ms | Flat-dir exFAT bottleneck addressed in Stage 3 |
| Dropped receipts | — | 0 | Zero in synthetic replay |
| Legacy edge eligibility | 0 | 0 | Verified strictly zero in `shadow-check` |

Note: `kxbtc15m_tick_{ts}.json` uses 1-second timestamp granularity, so multiple ticks within the same second overwrite the same filename; Stage 3 replaces the flat exFAT layout with a UTC-partitioned append-only spool.

## Adversarial Review Findings Resolved

An independent read-only adversarial review flagged 4 HIGH, 7 MEDIUM, and several LOW findings; all blocking and hardening items were resolved and covered by tests:

- **HIGH:** Cleared top-level `observation_id` on both post-build `verified()` failure and `ambiguous_market` ticks.
- **HIGH:** Guarded `utc(market_received)` in `build_decision_report` against naive/invalid datetimes.
- **HIGH:** Hardened `rollback_release` (regex + reserved IDs including `"current"`, symlink rejection, parent-boundary check) and `verify_release` (symlinked dir rejection, unsafe manifest paths, exact `RELEASE_FILES` set check).
- **MEDIUM:** Rejected stray `.pyc`/`__pycache__` files and writable modes in `verify_release`; ran `shadow-check` and `smoke` under Python `-I -B` with minimal allowlisted env (no secret/`PYTHONPATH` inheritance); added `O_NOFOLLOW` + root-containment read in `build_release`; bounded `clock_offset_s` (`abs(offset) < 1.0`) against `OverflowError`; stopped `timestamp_precision` from falling back to `receipt_utc` and returned `"invalid"` on malformed text; capped envelope `capture_events` at 16 entries without duplicated `book_evidence_issues`; broadened `_FORBIDDEN_ORDER_PATTERN`.
- **Closure fix discovered by `-I`:** Added missing transitive dependency `signal_engine.py` to `RELEASE_FILES` (verified full AST import closure).

## Security & Private-Data Check

- Zero secrets, API keys, credentials, or raw Verdant inputs committed.
- Zero live order endpoints or `approved_for_execution: true` flags.
- `btc15_release.py` rejects forbidden order tokens during both `build` and `verify`.

## Rollback

- Revert the PR for issue `#80` or reset to `rollback/pre-btc15-verdant-stage1` (`c476e69`).
- For any separately authorized future deployment, see `docs/plans/BTC15_VERDANT_STAGE1_DEPLOYMENT_PROPOSAL.md`.
