# Evidence — BTC15 Verdant Pipeline Stage 3 (#84)

- **Date:** 2026-12-30
- **Issue:** #84
- **Branch:** `feature/84-btc15-verdant-stage3`
- **Baseline:** `origin/cursor/kalshi-live-decision-system` @ `d21c9e7b10230015cb8ad7749f6f33f646033150` (PR #83)
- **Rollback tag:** `rollback/pre-btc15-verdant-stage3` @ `d21c9e7`
- **Live execution:** **DENIED** (`approved_for_execution` recursively enforced `False`)
- **Existing LaunchAgents / live monitor / `#65` trial / paper clocks:** **UNTOUCHED**

## Summary of Changes

1. **`kxbtc15m_spool.py`** (stdlib-only):
   - Private local spool (`0o700` dirs, `0o600` files, `O_NOFOLLOW`, `O_NONBLOCK`, `fstat` uid/mode/nlink checks, single-writer `writer.lock`).
   - UTC date/hour partitioning (`segments/YYYY/MM/DD/HH/seg_<YYYYMMDDTHH>_<seq:012d>.jsonl`) with auto-rotation on hour boundary or `max_segment_bytes`.
   - Persistent cross-process monotonic sequence recovered from `state.json`, manifests, unmanifested closed segments (mid-close crash safety), and active segments.
   - Trailing partial-line protection (`_ensure_trailing_newline`) so crash debris never corrupts subsequent appends.
   - Atomic segment close (`fsync` file + parent dir + non-clobbering `os.replace` + immutable SHA-256 manifest).
   - Bounded disk reserve (`min_free_bytes = 512 MiB`) and pending-segment backpressure (`max_pending_segments = 168`) raising `SpoolPausedError` cleanly even under `ENOSPC`.
   - Hash-verified archival (`archive_closed_segments`): rejects self-archiving, streams via random `O_EXCL` temp + `fsync` file & dir + read-back SHA-256 verification, repairs corrupt/partial archive copies, fails closed on corrupt `archived.json`, and gracefully returns `archive_unavailable` when SSD is unplugged. Zero automatic deletion of local or historical files.
   - Compatibility reader (`iter_records` with manifest timestamp pruning, per-record `payload_sha256` verification, and conflicting-duplicate sequence detection) and `export_compat_ticks` validated against `kxbtc15m_tick_reader.scan()` contracts (incl. 128 KiB limit).
2. **`scripts/verdant/btc15_spool.py`**:
   - Offline CLI: `status`, `archive` (with `--min-archive-free-bytes`), `verify`, `export-compat`, `benchmark`.
3. **`.agent/evidence/btc15-verdant-pipeline/live-schema-diagnostic-20261230.md`** (Priority 1 finding):
   - Documents sanitized live HTTP 200 schemas proving (a) REST `/markets` lacks `quote_time` (only slot-open `updated_time`), and (b) signed `/cfbenchmarks/values?id=BRTI` returns 3,600 fresh 1s samples rejected solely because Kalshi omits echoed `id: "BRTI"`.

## Synthetic Benchmark (Local APFS, 200 records)

| Metric | Old Flat exFAT Layout | Stage 3 UTC-Partitioned Spool |
|---|---:|---:|
| Read speed | ~36 opens/s (audit) | **4.29 ms** for 200 SHA-256-verified records (~46.6k rec/s) |
| Write latency (avg, incl. file+dir `fsync`) | — | **3.81 ms** |
| Closed segments (2 hours) | 200 separate files | **2** hourly segments |
| Avg bytes / record (compact synthetic) | — | **496.5 B** (~2.1 MB/day @ 20s poll) |
| Legacy edge eligibility | 0 | 0 |

## Adversarial Review Findings Resolved

Independent read-only review caught **6 HIGH**, **9 MEDIUM**, and **4 LOW** findings; all blocking and high-leverage hardening items were resolved and covered by regression tests:

- **HIGH #1:** Mid-close crash sequence recovery from unmanifested closed segments + non-clobbering close + conflict error on duplicate sequence in `iter_records`.
- **HIGH #2:** Strict path/name/suffix confinement on `state.json["active_segment"]` and `_close_active_segment`.
- **HIGH #3:** Streamed `_copy_atomic_and_verify` with random `O_EXCL` temp, `O_NOFOLLOW`/`fstat`, safe temp-only cleanup, and parent dir `fsync`.
- **HIGH #4:** Bounded `readline(MAX_RECORD_BYTES + 1)` + drain loop + `O_NONBLOCK` + `fstat` uid/mode/nlink checks.
- **HIGH #5:** `_ensure_trailing_newline` before appending + `verify_spool` fails when `bad_lines > 0`.
- **HIGH #6:** Distinguished `ENOENT` from corrupt/oversized `archived.json` (fails closed, 32 MiB cap).
- **MEDIUM #7–#15:** Fixed macOS `/var` temp resolve in `benchmark`; added `_fsync_dir`; aligned `MAX_RECORD_BYTES` with `kxbtc15m_tick_reader.LIMIT` (128 KiB) and validated `export_compat_ticks` + benchmark payload; recursive `approved_for_execution` guard; self-archiving rejection + `OSError`-guarded `archive_free_fn` + single-read manifest; `payload_sha256` verification + manifest pruning + concurrent-rotation `FileNotFoundError` handling in `iter_records`; missing local segment + archived manifest hash check in `verify_spool`; `best_effort=True` pause status writes preventing `ENOSPC` from masking `SpoolPausedError`.

## Security & Private-Data Check

- Zero network/HTTP imports, zero order paths, zero secrets, zero raw Verdant inputs committed.
- Zero automatic deletion of local or historical segment files.

## Rollback

- Revert the PR for issue `#84` or reset to `rollback/pre-btc15-verdant-stage3` (`d21c9e7`).
- Live Stage 1 monitor, other LaunchAgents, and paper clocks were never modified.
