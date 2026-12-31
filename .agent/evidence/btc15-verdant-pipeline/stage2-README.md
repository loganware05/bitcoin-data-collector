# Evidence — BTC15 Verdant Pipeline Stage 2 (#82)

- **Date:** 2026-12-30
- **Issue:** #82
- **Branch:** `feature/82-btc15-verdant-stage2`
- **Baseline:** `origin/cursor/kalshi-live-decision-system` @ `15f97d0efdcd54e0e590fae760ca0a83a8a21f12` (PR #81)
- **Rollback tag:** `rollback/pre-btc15-verdant-stage2` @ `15f97d0`
- **Live execution:** **DENIED** (`approved_for_execution: false`, zero order endpoints)
- **Existing LaunchAgents / live monitor / `#65` trial / paper clocks:** **UNTOUCHED**

## Summary of Changes

1. **`kxbtc15m_settlement_adapter.py`** (stdlib-only, adapted from MIT-licensed `kalshi_toolbox/paper/capture.py` in `ryanfrigo/kalshi-ai-trading-bot`):
   - `parse_strict_json`: byte cap (2 MiB), UTF-8, dict root, duplicate-key rejection, `NaN`/`Infinity` rejection.
   - `normalize_finalized_market`: finalized-only binary `KXBTC15M` normalization, rejects `is_provisional` (anything other than `None`/`False`), rejects missing `finalized_at` (never synthesizes from fetch time), normalizes round-dollar strikes with `format(..., "f")` (preventing scientific-notation crashes), normalizes `settlement_value_dollars` via `dollar_units()` (`"1.0000"`/`"0.0000"`), and verifies payout consistency via `validate_settlement_payout`.
   - `fetch_finalized_pages`: bounded retries on `429` (`Retry-After` clamped) / `5xx` / transport errors, fail-fast on non-retryable `4xx`, opaque cursor loop/repeated-cursor/limit checks (handling `{"cursor": null, "next": "..."}`), explicit completion states (`exhausted`, `page_limit`, `repeated_cursor`, `partial`, `empty`, `request_failed`, `invalid_response`).
   - `ReadOnlyKalshiPageTransport`: anonymous GET-only transport with host allowlist (`api.elections.kalshi.com`, `external-api.kalshi.com`), series lock (`KXBTC15M`), validated `timeout_s`/`max_bytes`/`cursor`, and byte cap.
   - `write_receipt_archive` / `load_receipt_archive`: owner-only `0o700` dirs / `0o600` files, `O_NOFOLLOW` + `fstat` (uid/mode/nlink) + bounded reads, immutable content-addressed pages, completion marker written **before** appending to `receipts.jsonl` (so conflicting/duplicate `capture_id` never mutates receipts), and marker-vs-page cross-check (`received_utc`, `cursor_out`, `capture_id`, `pages_count`, `raw_row_count`).
2. **`kxbtc15m_settlement_store.py`** (reuses merged `kxbtc15m_evidence`, `kxbtc15m_label_history`, `kxbtc15m_tick_reader`):
   - Private SQLite DB (`settlement-v2.sqlite`, `0o600`, `O_NOFOLLOW`, `fstat` uid/mode/nlink, locked with `writer.lock`).
   - One chronological settlement history per contract (`contract_history(ticker)`) retaining all late corrections with `first_received_utc`/`latest_received_utc` and deterministic `correction_seq`.
   - Separate counts: `unique_finalized_contracts`, `matched_contracts`, `unmatched_decisions`, `unmatched_outcomes` (excluding conflicted contracts), `late_correction_contracts`, `conflicts`, `verified_observations`, `verified_days`, `legacy_quarantined_rows`.
   - Strict good-generation preservation: `last_good.json` updates **only** when `harvest_state == "exhausted"`, `not capture.errors`, `accepted > 0`, `unique_finalized_contracts > 0`, and no `root_unavailable`.
   - Independent status view (`read_status`): reports `healthy`, `stale`, `degraded` (with `stale` preserved independently), `failed`, or `unavailable`, validating `gen-<id>.json` digest and `is_good is True` and reading `cutoff_utc` from the digest-verified artifact.
   - Legacy quarantine table with SQL `CHECK(provenance = 'legacy_unverified' AND counts_as_edge_evidence = 0)`.
3. **`scripts/verdant/btc15_settlement_sync.py`**:
   - Offline CLI (`ingest-archive`, `ingest-pages`, `status`, `history`), preserving each page's recorded `received` timestamp and reading pages with `O_NOFOLLOW` + byte cap.

## Adversarial Review Findings Resolved

Read-only adversarial review identified **3 HIGH**, **6 MEDIUM**, and **6 LOW** findings; all blocking and hardening items were resolved and covered by regression tests:

- **HIGH #1:** Fixed round-dollar strike/expiration scientific-notation crash (`str(d.normalize())` → `format(d.normalize(), "f")`).
- **HIGH #2:** Required `accepted > 0` and `not capture.errors` in the current generation before updating `last_good.json` (blocking all-rejected `exhausted` runs from overwriting last-good state).
- **HIGH #3:** Cross-checked `completion_<id>.json` `received_utc`, `cursor_out`, `capture_id`, `approved_for_execution`, `pages_count`, and `raw_row_count` against the SHA-256-verified page JSON in `load_receipt_archive`.
- **MEDIUM #4–#9:** Added `O_NOFOLLOW` + `fstat` (uid/mode/nlink) + bounded reads across archive/store/CLI; wrote completion marker before appending to `receipts.jsonl`; normalized `settlement_value_dollars` via `dollar_units()`; handled out-of-order `first_received_utc` and deterministic `correction_seq`; separated `conflict_contracts` from `unmatched_outcomes`; hardened `read_status` against corrupt JSON, unverified cutoffs, and degraded+stale precedence.
- **LOW #10–#15:** Tightened `is_provisional` check; handled `{"cursor": null, "next": "p2"}`; avoided creating dirs/DB on read-only paths; used compact JSON in `_capture_from_pages_file`; validated `timeout_s`/`max_bytes`/`cursor`; added SQL `CHECK` constraint on `legacy_imports`.

## Security & Private-Data Check

- Zero live order endpoints, zero auth headers, zero secrets, zero raw Verdant inputs committed.
- `approved_for_execution` hardcoded `False` everywhere.

## Rollback

- Revert the PR for issue `#82` or reset to `rollback/pre-btc15-verdant-stage2` (`15f97d0`).
- Live Stage 1 monitor (`com.verdant.btc-kalshi.kxbtc15m-monitor`) and paper clocks were never modified.
