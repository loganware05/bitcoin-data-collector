# BTC15 Gzip-6 Spool, 1s Ring Buffer & Sustained WS v2 Collector Evidence (Issue #92)

- **Date:** 2026-12-31 UTC
- **Branch:** `feature/92-btc15-ws-gzip-collector`
- **Base:** `cursor/kalshi-live-decision-system` (`8846530`, merge of PR #91)
- **Rollback tag:** `rollback/pre-btc15-ws-gzip-collector` (`8846530`)
- **Execution gate:** `approved_for_execution: false` throughout; no LaunchAgent installed, live `stage4-87c6343` monitor, paper clocks, `#65`, and other LaunchAgents untouched.

## Summary of Changes

1. **Opt-in `gzip-6` closed-segment compression (`kxbtc15m_spool.py`):**
   - Atomic `.jsonl.gz` close (`mtime=0`, `O_EXCL | O_NOFOLLOW`, `os.link` non-clobbering, `fsync` file + dir) with immutable manifest storing both compressed `sha256`/`byte_count` and `uncompressed_sha256`/`uncompressed_byte_count` (`compression: "gzip"`).
   - Removes `.active` only after `.gz` + manifest are durable; recovery reconciles both `.active` + `.gz` partial-close crashes (valid manifest → clean unlink; missing manifest matching bytes → manifest rebuild + unlink; divergent/extra records → quarantined without appending).
   - Bounded decompression bomb cap (`MAX_DECOMPRESSED_SEGMENT_BYTES = 128 MiB`) enforced in `_parse_segment_lines`, `_drain_to_newline`, and `_sha256_gzip_uncompressed`; rejects `max_segment_bytes > MAX_DECOMPRESSED_SEGMENT_BYTES` when `compress_closed=True`.
   - Default `compress_closed=False` preserves 100% compatibility with existing Stage 3 callers.
2. **Causal 1-second downsampled snapshot ring buffer (`kxbtc15m_ws_recorder.py`):**
   - `_history_1s` (default `3600` entries/ticker = 1 hour at 1 Hz) records the **first** delta per UTC second (no intra-second look-ahead) and forces entries on every snapshot/invalidation so broken baselines are never masked.
   - `book_at_or_before` checks exact history first and falls back to `_history_1s` only when `cutoff` predates the exact window.
   - Added `evict_ticker()` for bounded memory across 96 daily 15-minute slot rotations.
3. **Sustained read-only WS v2 collector (`scripts/verdant/btc15_ws_collector.py`):**
   - Allowlisted `orderbook_delta` + `ticker` only, automatic 15-minute slot rotation with `pending_subs` exact-ticker binding, `evict_ticker()` on unsubscribed expired slots, exponential reconnect backoff (reset after 5s healthy uptime), explicit `connection_reset` spool markers, batched `compress_closed=True` writer serialized against async SSD archival via `asyncio.Lock` (no event-loop block or `BlockingIOError` collision), and atomic private `collector_status.json` heartbeat.

## Live 60s End-to-End Smoke Verification

| Metric | Value |
|---|---:|
| Ticker | `KXBTC15M-26DEC310145-45` |
| Elapsed | 65.24s (60s capture + clean shutdown/verify) |
| Raw WS frames | **70,582** (~**1,176 frames/sec**) |
| Snapshots / Deltas / Tickers | `1` / `70,520` / `59` |
| Sequence gaps / Resets / Rejected | **`0` / `0` / `0`** |
| Max writer queue depth | `1,242` / `50,000` |
| Closed `.jsonl.gz` segments / leftover `.active` | **`8` / `0`** |
| Uncompressed → `gzip -6` | `60,613,412` B → **`5,054,491` B (`11.99×`, `71.6 B/event`)** |
| Raw wire bytes | `21,811,417` B (disk footprint is **4.3× smaller than raw wire**) |
| `spool_ok` / `last_error` / `paused_reason` | **`true` / `null` / `null`** |
| Extrapolated peak/day (`@ 1,176 fps`) | **~6.70 GB/day** (vs ~80 GB/day uncompressed!) |

## Adversarial Review Fixes

All HIGH (5), MEDIUM (5), and LOW findings from the independent read-only reviewer were fixed and covered by unit tests:
- Partial-close `.active` + `.gz` reconciliation & non-clobbering atomic `_write_immutable_json` (`os.link`).
- `_drain_to_newline` gzip byte-budget cap + `max_segment_bytes <= MAX_DECOMPRESSED_SEGMENT_BYTES` guard.
- Async `archive_closed_segments` serialized with `asyncio.Lock` against `_writer_loop` (eliminates event-loop blocking & `writer.lock` `BlockingIOError` crash).
- `evict_ticker()` wired into slot rotation; reconnect `discover_open_tickers` wrapped in `try/except`; `pending_subs` exact-ticker binding; channel-scoped survivor resubscribe; `send_lock` re-check on resubscribe; `_ensure_private_dir` in `_write_private_json`; `O_NONBLOCK` on active appends; fail-closed `_tail_max_sequence` on corrupt `.gz`; per-segment error isolation in `verify_spool`.

## Rollback

```bash
git checkout rollback/pre-btc15-ws-gzip-collector
```
