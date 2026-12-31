# Evidence — BTC15 Verdant Pipeline Stage 4 + `signed_brti` Fix (#86)

- **Date:** 2026-12-30
- **Issue:** #86
- **Branch:** `feature/86-btc15-verdant-stage4`
- **Baseline:** `origin/cursor/kalshi-live-decision-system` @ `4dde4210c65fc39a1a0a7de79da565b899da34e0` (PR #85)
- **Rollback tag:** `rollback/pre-btc15-verdant-stage4` @ `4dde421`
- **Live execution:** **DENIED** (`approved_for_execution` hardcoded `False`; read-only channels `orderbook_delta` + `ticker` only)
- **Existing LaunchAgents / live monitor / `#65` trial / paper clocks:** **UNTOUCHED**

## Summary of Changes

1. **`signed_brti` live response fix (`kxbtc15m_index_provider.py`, `kalshi_client.py`)**:
   - Added explicit `request_id: str | None = None` opt-in parameter passed only by `KalshiClient.fetch_cf_brti_observation()` (`request_id="BRTI"` on allowlisted endpoints).
   - Preserves strict echoed-`id` requirement when `request_id` is omitted.
   - Hardened `bad_meta` / `type != "value"` / `success` / `error` / `status == "error"` checks across **all three** levels (`data`, `body`, `row`), rejecting `avg_60s`, `historical`, `revised`, `is_revised`, `amended`, empty payloads, stale/future timestamps, and conflicting echoed identifiers.
2. **`kxbtc15m_ws_recorder.py`** (stdlib-only, modeled on MIT-licensed `kalshi_toolbox/clients/kalshi_ws.py` in `ryanfrigo/kalshi-ai-trading-bot`):
   - `validate_ws_subscription`: exact host allowlist, read-only channels (`orderbook_delta`, `ticker` only — rejects `fill`/`order`/empty generators), strict `KXBTC15M-` ticker regex rejecting degenerate `..` paths.
   - `BookStreamProcessor`: deterministic per-`sid` sequence tracking, exact integer ten-thousandths pricing supporting `tapered_deci_cent` (`0.0010` ticks), dual-unit conflict rejection (`price`/`price_dollars`, `delta`/`delta_fp`, snapshot `yes`/`yes_dollars`), non-decreasing `received_utc` enforcement, `stale_snapshot_seq` & `ticker_switched` invalidation, full invalidation on `missing_monitor_marker` / `sequence_gap` / `crossed_book` / `negative_level_size` / malformed snapshots / `connection_reset`, sanitized ticker metadata, bounded per-ticker history (`_MAX_HISTORY_PER_TICKER = 2000`), and deep-copied `book_at_or_before`.
   - `estimate_fill`: supports `Decimal` / numeric quantities with bounded magnitude (`<= 1e9`), single-step `Decimal` VWAP over opposing bids, and fail-closed `no_continuous_baseline` after any gap or reset.
   - `record_frame_to_spool`: writes ordered WS events directly into the Stage 3 UTC-partitioned append-only spool (`kxbtc15m_spool`).
3. **`scripts/verdant/btc15_ws_recorder.py`**:
   - Offline CLI (`replay-check`, `measure-storage`) with `O_NOFOLLOW | O_NONBLOCK` + `fstat` regular-file checks + bounded `readline`, finite duration validation, accurate gap/reset/total-byte counts, and preserved symlink checks on `--spool-dir`.

## Adversarial Review Findings Resolved

Read-only adversarial review flagged **4 HIGH**, **8 MEDIUM**, and **6 LOW** findings; all blocking and key hardening items were resolved and covered by regression tests:

- **HIGH #1:** Enforced non-decreasing `received_utc` in `process_frame` and removed early `break` in `book_at_or_before`.
- **HIGH #2:** Invalidated old ticker on `sid` ticker switch, rejected `stale_snapshot_seq`, invalidated incoming ticker on `crossed_book`, and invalidated active `_SidBook` instances on `missing_monitor_marker`.
- **HIGH #3:** Extended `type != "value"`, 60s-average denylist, `success`/`error`/`status`, and revised/historical alias checks across `data`, `body`, and `row` in `signed_brti`.
- **HIGH #4:** Switched `scripts/verdant/btc15_ws_recorder.py` to `O_NOFOLLOW | O_NONBLOCK` + `fstat` + bounded `readline`, removed hardcoded `min_free_bytes=0`.
- **MEDIUM #5–#12:** Accepted `Decimal` in `estimate_fill` with bounded magnitude; invalidated existing book on malformed snapshot; rejected conflicting dual-unit/dual-field prices, deltas, and snapshots; used single-step `Decimal` VWAP; sanitized non-finite floats in `_handle_ticker`; stopped resolving symlinked `--spool-dir` in CLI; validated finite `duration_seconds`; materialized generator args and tightened `_TICKER_RE` in `validate_ws_subscription`; counted all gap/reset event kinds and all regular spool bytes.
- **LOW #13–#16:** Checked duplicate levels before skipping zero quantity; bounded `_history` memory; returned deep copy from `book_at_or_before`; truncated `msg_type` in `unsupported_type:...`.

## Live Validation Note (Separate Rollout Approval Required)

After PR #86 merges, a new pinned Stage 1+4 release can be built with `scripts/verdant/btc15_release.py` to immediately unlock live verified `cf_benchmarks` BRTI observations (separate from WS v2 live pilot approval).

## Rollback

- Revert the PR for issue `#86` or reset to `rollback/pre-btc15-verdant-stage4` (`4dde421`).
- Live Stage 1 monitor, other LaunchAgents, and paper clocks were never modified.
