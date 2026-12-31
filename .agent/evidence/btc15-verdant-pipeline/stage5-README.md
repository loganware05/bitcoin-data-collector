# Evidence — BTC15 Verdant Pipeline Stage 5 (#88) + Live `stage4-87c6343` Rollout

- **Date:** 2026-12-31
- **Issue:** #88
- **Branch:** `feature/88-btc15-verdant-stage5`
- **Baseline:** `origin/cursor/kalshi-live-decision-system` @ `87c6343dbf4bd9b4c6aca47ce9b5d078508729d1` (PR #87)
- **Rollback tag:** `rollback/pre-btc15-verdant-stage5` @ `87c6343`
- **Live execution:** **DENIED** (`approved_for_execution` hardcoded `False`)

## Live Pinned Monitor Rollout (`stage1-f33d639` → `stage4-87c6343`)

- Built & verified immutable 22-file release `~/.local/share/verdant-btc-kalshi/releases/stage4-87c6343` (previous `stage1-f33d639` preserved for instant rollback).
- Atomically swapped `current -> stage4-87c6343`.
- **Verified live result:** `settlement_index_source: "cf_benchmarks"`, `index_status: "verified"`, `$51,232.69`, `approved_for_execution: false` (remaining rejection is solely REST `/markets`'s absent `quote_time`, confirming Stage 4 WS v2 is the final piece for `counts_as_edge_evidence: true`).
- While Verdant SSD was unplugged, the monitor seamlessly wrote atomic ticks + `trace_v1/monitor_trace.jsonl` to ADR-003 local staging (`~/.local/share/verdant-btc-kalshi/live_outputs/kxbtc15m/`).

## Summary of Stage 5 Changes

1. **`kxbtc15m_context_feed.py`** (stdlib-only):
   - Versioned context envelope (`btc15.context.feed.v1`) recording collection start/completion, per-source availability, UTC boundary slot, and explicit `horizon_24h_preserved: true`.
   - `evaluate_utc_schedule`: exact UTC boundary flooring (`math.floor`), refuses stacking (`job_in_flight`), skips completed slots, detects future-clock skew (`clock_skew_future_last_completed`).
   - `is_forbidden_feature`: zero-width/separator/case-normalized denylist blocking future, label, settlement, outcome, and post-decision model columns while preserving legitimate features such as `realized_vol_15m`.
   - `build_context_snapshot`: enforces `collection_completed_utc <= decision_utc`, source availability against `source_meta`, causal `bar_close_utc <= available_at_utc <= decision_utc`, and marks empty/NaN fields explicitly as `None` (never imputing `0`).
   - `join_btc15_outcomes`: separate BTC15 outcome join using verified provenance allowlist, quarantining conflicting `(result, expiration_value, floor_strike, close_time)` and non-binary revisions, rejecting premature (`first_received_utc < close_time`), future (`>= cutoff_utc`), and post-close context snapshots.
   - `purged_time_contract_split`: strict contract-disjoint time split with overlapping horizon purge + embargo (explicit `ValueError` instead of `assert`, validated `int` embargo and `label_end_utc >= decision_utc`).
   - `fit_transform_train_only`: fits mean/std/median strictly on train rows, drops empty and IEEE-754 constant columns (`min == max` before variance), handles overflow/non-finite safely, and rejects forbidden columns.
   - `benchmark_reduced_feeds`: deduplicated coverage/byte-savings comparison before dropping any upstream feed.
2. **`scripts/verdant/btc15_context_check.py`**:
   - Offline CLI (`check-schedule`, `benchmark-feeds`) with `O_NOFOLLOW | O_NONBLOCK`, `fstat`, fast size check, strict `parse_constant`, and `allow_nan=False` output.

## Adversarial Review Findings Resolved

Read-only adversarial review flagged **4 HIGH**, **5 MEDIUM**, and **2 LOW** findings; all resolved and covered by tests:

- **HIGH #1:** Enforced `bar_close_utc <= available_at_utc <= decision_utc` and `collection_completed_utc <= decision_utc`.
- **HIGH #2:** Included `close_time` in conflict detection and quarantined tickers with any non-`yes`/`no` revision.
- **HIGH #3:** Switched `provenance` to an allowlist, required `first_received_utc >= close_time`, filtered `finalized_at >= cutoff_utc`, and required non-empty `floor_strike`/`expiration_value`.
- **HIGH #4:** Fixed overly broad `"realized_"` prefix (unblocking `realized_vol_15m`), normalized zero-width/separator bypasses, and added missing leakage aliases.
- **MEDIUM #5–#9:** Fixed IEEE-754 constant-column trap (`min == max`), `OverflowError`/`math.isfinite` guards, `source_meta` enforcement, `label_end_utc >= decision_utc` + non-`assert` disjointness check, `parse_constant` + `allow_nan=False` in CLI, deduplicated `benchmark_reduced_feeds`, and `collection_completed_utc < close_dt` in `join_btc15_outcomes`.
- **LOW #10–#11:** Used `math.floor` in `align_utc_slot`, flagged future `last_completed_slot` clock skew, and fast-failed oversized CLI files.

## Security & Private-Data Check

- Zero network imports, zero order paths, zero secrets, zero raw Verdant inputs committed.
- Existing 24-hour workflow remains completely untouched (`horizon_24h_preserved: true`).

## Rollback

- Code rollback: revert the PR for issue `#88` or reset to `rollback/pre-btc15-verdant-stage5` (`87c6343`).
- Monitor release rollback: `python3 scripts/verdant/btc15_release.py rollback --dest-root "$HOME/.local/share/verdant-btc-kalshi/releases" --target stage1-f33d639`.
