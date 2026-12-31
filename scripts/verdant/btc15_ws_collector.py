#!/usr/bin/env python3
"""Sustained read-only Kalshi WebSocket v2 collector for BTC15 (Issue #92).

Connects strictly to allowlisted Kalshi WS v2 public market-data channels
(`orderbook_delta`, `ticker`), rotates subscriptions across 15-minute slot
boundaries, reconnects with exponential backoff, persists ordered events into a
Stage 3 local spool with **gzip-6 closed-segment compression** (~12x smaller:
54.3 GB/d -> ~4.5 GB/d at mid-slot peak), and maintains a causal 1-second
downsampled snapshot ring buffer for in-memory fillability checks.

Safety invariants:
- Read-only market data only (zero `fill`, order, or private channels).
- Never prints API keys, private key paths, signatures, or auth headers.
- `approved_for_execution` is always `false`.
- Does not install LaunchAgents or touch existing monitors, clocks, or `#65`.
"""

from __future__ import annotations

import argparse
import asyncio
import json
import math
import os
import re
import secrets
import signal
import stat
import sys
import time
from collections import Counter
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

REPO_ROOT = Path(__file__).resolve().parents[2]
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

from kalshi_client import KalshiClient
from kxbtc15m_spool import (
    DEFAULT_MAX_SEGMENT_BYTES,
    DEFAULT_MIN_FREE_BYTES,
    MAX_DECOMPRESSED_SEGMENT_BYTES,
    MAX_RECORD_BYTES,
    SpoolPausedError,
    _check_regular_fd,
    _ensure_private_dir,
    _fsync_dir,
    append_records_batch,
    archive_closed_segments,
    close_active_segment,
    verify_spool,
)
from kxbtc15m_ws_recorder import (
    ALLOWED_CHANNELS,
    WS_PATH,
    WS_RECONNECT_POLICY,
    BookStreamProcessor,
    validate_ws_subscription,
)
from scripts.verdant.btc15_ws_pilot import (
    DEFAULT_CHANNELS,
    DEFAULT_WS_HOST,
    _handle_control_frame,
    _redact_text,
    build_resubscribe_commands,
    build_subscribe_command,
    discover_open_tickers,
    ws_headers_kwarg,
)

DEFAULT_COLLECTOR_SPOOL = Path.home() / ".local" / "share" / "verdant-btc-kalshi" / "ws_collector_spool"
DEFAULT_COLLECTOR_PENDING_SEGMENTS = 1000
DEFAULT_DISCOVER_INTERVAL_S = 30.0
DEFAULT_ARCHIVE_INTERVAL_S = 300.0
DEFAULT_STATUS_INTERVAL_S = 15.0
MAX_WRITER_QUEUE = 50000
WRITER_BATCH_SIZE = 250
WRITER_BATCH_WAIT_S = 0.05
RESUBSCRIBE_COOLDOWN_S = 5.0
MAX_RESUBSCRIBES_PER_CONN = 20
MAX_REJECTED_REASON_KEYS = 64
HEALTHY_UPTIME_RESET_S = 5.0
_REDACT_SAFE_NAME = re.compile(r"^[A-Za-z0-9_.:-]{1,64}$")


def next_backoff_s(current_s: float) -> float:
    """Compute next exponential reconnect delay capped by `WS_RECONNECT_POLICY`."""
    cur = max(WS_RECONNECT_POLICY["initial_backoff_s"], float(current_s))
    return min(WS_RECONNECT_POLICY["max_backoff_s"], cur * WS_RECONNECT_POLICY["multiplier"])


def diff_tickers(current: set[str], discovered: set[str]) -> tuple[list[str], list[str]]:
    """Return `(to_subscribe, to_unsubscribe)` sorted ticker lists."""
    return sorted(discovered - current), sorted(current - discovered)


def _write_private_json(path: Path, payload: dict[str, Any]) -> None:
    _ensure_private_dir(path.parent)
    tmp = path.parent / f".{path.name}.tmp.{os.getpid()}.{secrets.token_hex(8)}"
    data = (json.dumps(payload, indent=2, sort_keys=True, allow_nan=False) + "\n").encode("utf-8")
    fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW, 0o600)
    try:
        with os.fdopen(fd, "wb") as stream:
            _check_regular_fd(fd, tmp, require_private=True)
            stream.write(data)
            stream.flush()
            os.fsync(fd)
        os.replace(tmp, path)
        _fsync_dir(path.parent)
    finally:
        tmp.unlink(missing_ok=True)


def _dir_regular_bytes(root: Path) -> int:
    total = 0
    for dp, _, fns in os.walk(root, followlinks=False):
        for fn in fns:
            fp = Path(dp) / fn
            try:
                fst = os.lstat(fp)
            except OSError:
                continue
            if stat.S_ISREG(fst.st_mode):
                total += fst.st_size
    return total


def _sids_for_tickers(sid_info: dict[int, dict[str, Any]], targets: set[str]) -> list[int]:
    return sorted(
        sid
        for sid, meta in sid_info.items()
        if any(t in targets for t in meta.get("tickers", []))
    )


async def run_collector(
    *,
    host: str,
    channels: list[str],
    spool_dir: Path,
    client: KalshiClient,
    duration_seconds: float = 0.0,
    max_markets: int = 3,
    explicit_tickers: list[str] | None = None,
    min_free_bytes: int = DEFAULT_MIN_FREE_BYTES,
    max_segment_bytes: int = DEFAULT_MAX_SEGMENT_BYTES,
    max_pending_segments: int = DEFAULT_COLLECTOR_PENDING_SEGMENTS,
    discover_interval_s: float = DEFAULT_DISCOVER_INTERVAL_S,
    archive_root: Path | None = None,
    archive_interval_s: float = DEFAULT_ARCHIVE_INTERVAL_S,
    min_archive_free_bytes: int = 0,
    compress_closed: bool = True,
) -> dict[str, Any]:
    import websockets

    if isinstance(duration_seconds, bool) or not math.isfinite(duration_seconds) or duration_seconds < 0:
        raise ValueError("duration_seconds must be finite and >= 0")
    if compress_closed and max_segment_bytes > MAX_DECOMPRESSED_SEGMENT_BYTES:
        raise ValueError("max_segment_bytes_exceeds_decompressed_cap")
    if any(ch not in ALLOWED_CHANNELS for ch in channels):
        raise ValueError("disallowed_ws_channel")
    if not client.authenticated:
        raise RuntimeError("kalshi_auth_missing")

    # Validate host & channels upfront (with placeholder ticker if discovering dynamically).
    initial_tickers = list(explicit_tickers) if explicit_tickers else discover_open_tickers(client, max_markets)
    if not initial_tickers:
        raise RuntimeError("no_open_kxbtc15m_markets")
    validate_ws_subscription(host, channels, initial_tickers)

    _ensure_private_dir(spool_dir)
    status_path = spool_dir / "collector_status.json"
    stop_event = asyncio.Event()

    loop = asyncio.get_running_loop()
    for sig in (signal.SIGINT, signal.SIGTERM):
        try:
            loop.add_signal_handler(sig, stop_event.set)
        except NotImplementedError:
            pass

    proc = BookStreamProcessor()
    event_counts: Counter[str] = Counter()
    control_acks: Counter[str] = Counter()
    control_errors: list[dict[str, Any]] = []
    rejected_reasons: Counter[str] = Counter()
    active_tickers: set[str] = set(initial_tickers)
    reconnects = 0
    raw_frames = 0
    raw_ws_bytes = 0
    max_queue_depth = 0
    paused_reason: str | None = None
    last_error: str | None = None
    last_archive_state: str | None = None
    last_archive_errors: list[str] = []
    clock_backward_steps = 0
    last_rec_dt: datetime | None = None
    backoff_s = WS_RECONNECT_POLICY["initial_backoff_s"]
    t0 = time.monotonic()
    deadline = (t0 + duration_seconds) if duration_seconds > 0 else None
    started_utc = datetime.now(UTC).isoformat()
    last_status_t = 0.0
    last_archive_t = t0
    spool_io_lock = asyncio.Lock()
    archive_task: asyncio.Task[None] | None = None

    def _record_rejected_reason(reason: str) -> None:
        key = reason[:64]
        if key in rejected_reasons or len(rejected_reasons) < MAX_REJECTED_REASON_KEYS:
            rejected_reasons[key] += 1
        else:
            rejected_reasons["other"] += 1

    def _emit_status(state: str, *, force: bool = False) -> None:
        nonlocal last_status_t
        now_m = time.monotonic()
        if not force and now_m - last_status_t < DEFAULT_STATUS_INTERVAL_S:
            return
        last_status_t = now_m
        payload = {
            "schema": "btc15.ws.collector.status.v1",
            "state": state,
            "started_utc": started_utc,
            "updated_utc": datetime.now(UTC).isoformat(),
            "elapsed_seconds": round(now_m - t0, 3),
            "host": host,
            "path": WS_PATH,
            "channels": list(channels),
            "active_tickers": sorted(active_tickers),
            "compress_closed": compress_closed,
            "raw_frames": raw_frames,
            "raw_ws_bytes": raw_ws_bytes,
            "snapshots": event_counts["orderbook_snapshot"],
            "deltas": event_counts["orderbook_delta"],
            "ticker_events": event_counts["ticker"],
            "sequence_gaps": proc.gaps_detected,
            "resets": proc.resets_recorded,
            "reconnects": reconnects,
            "rejected_frames": proc.rejected_frames,
            "rejected_reasons": dict(rejected_reasons),
            "control_acks": dict(control_acks),
            "max_queue_depth": max_queue_depth,
            "clock_backward_steps": clock_backward_steps,
            "paused_reason": paused_reason,
            "last_error": last_error,
            "last_archive_state": last_archive_state,
            "last_archive_errors": last_archive_errors[:5],
            "approved_for_execution": False,
        }
        try:
            _write_private_json(status_path, payload)
        except OSError:
            pass

    async def _run_archive_job() -> None:
        nonlocal last_archive_state, last_archive_errors
        if archive_root is None:
            return
        try:
            async with spool_io_lock:
                res = await asyncio.to_thread(
                    archive_closed_segments,
                    spool_dir,
                    archive_root,
                    min_archive_free_bytes=min_archive_free_bytes,
                )
            last_archive_state = str(res.get("state"))
            last_archive_errors = [_redact_text(str(e), 120) for e in res.get("errors", [])]
        except Exception as exc:  # noqa: BLE001
            last_archive_state = f"archive_error:{type(exc).__name__}"

    def _maybe_archive(*, force: bool = False) -> None:
        nonlocal last_archive_t, archive_task
        if archive_root is None:
            return
        if archive_task is not None and not archive_task.done():
            return
        now_m = time.monotonic()
        if not force and now_m - last_archive_t < archive_interval_s:
            return
        last_archive_t = now_m
        archive_task = asyncio.create_task(_run_archive_job())

    _emit_status("starting", force=True)
    uri = f"wss://{host}{WS_PATH}"
    first_attempt = True

    while not stop_event.is_set() and paused_reason is None:
        if deadline is not None and time.monotonic() >= deadline:
            break
        if not first_attempt:
            reconnects += 1
            delay = backoff_s
            if deadline is not None:
                delay = min(delay, max(0.0, deadline - time.monotonic()))
            if delay > 0:
                try:
                    await asyncio.wait_for(stop_event.wait(), timeout=delay)
                    break
                except asyncio.TimeoutError:
                    pass
            backoff_s = next_backoff_s(backoff_s)
        first_attempt = False

        if not explicit_tickers:
            try:
                discovered = await asyncio.to_thread(discover_open_tickers, client, max_markets)
            except Exception as exc:  # noqa: BLE001
                err_name = type(exc).__name__
                last_error = f"discover_error:{err_name if _REDACT_SAFE_NAME.fullmatch(err_name) else 'error'}"
                _emit_status("reconnecting", force=True)
                continue
            if discovered:
                active_tickers = set(discovered)
        if not active_tickers:
            last_error = "no_open_kxbtc15m_markets"
            continue

        validate_ws_subscription(host, channels, sorted(active_tickers))
        headers = client._auth_headers(method="GET", path=WS_PATH)
        hdr_kwarg = ws_headers_kwarg(websockets.connect, headers)
        cmd_seq = 0

        def next_id() -> int:
            nonlocal cmd_seq
            cmd_seq += 1
            return cmd_seq

        sid_info: dict[int, dict[str, Any]] = {}
        pending_subs: dict[int, list[str]] = {}
        last_resubscribe: dict[str, float] = {}
        resubscribes_sent = 0
        last_discover_t = time.monotonic()
        conn_started_m = time.monotonic()

        try:
            async with websockets.connect(
                uri,
                ping_interval=WS_RECONNECT_POLICY["ping_interval_s"],
                ping_timeout=WS_RECONNECT_POLICY["ping_timeout_s"],
                open_timeout=15.0,
                close_timeout=5.0,
                max_size=MAX_RECORD_BYTES * 8,
                **hdr_kwarg,
            ) as ws:
                conn_stop = asyncio.Event()
                send_lock = asyncio.Lock()
                queue: asyncio.Queue[tuple[Any, datetime] | None] = asyncio.Queue(maxsize=MAX_WRITER_QUEUE)

                # Explicit connection_reset marker on reconnect so breaks are never hidden.
                if reconnects > 0:
                    reset_now = datetime.now(UTC)
                    if last_rec_dt is not None and reset_now < last_rec_dt:
                        reset_now = last_rec_dt
                    last_rec_dt = reset_now
                    queue.put_nowait(({"type": "connection_reset"}, reset_now))

                async def _writer_loop() -> None:
                    nonlocal paused_reason, resubscribes_sent
                    saw_sentinel = False
                    while not saw_sentinel:
                        item = await queue.get()
                        if item is None:
                            queue.task_done()
                            break
                        batch: list[tuple[Any, datetime]] = [item]
                        while len(batch) < WRITER_BATCH_SIZE:
                            try:
                                nxt = queue.get_nowait()
                            except asyncio.QueueEmpty:
                                try:
                                    nxt = await asyncio.wait_for(queue.get(), timeout=WRITER_BATCH_WAIT_S)
                                except asyncio.TimeoutError:
                                    break
                            if nxt is None:
                                queue.task_done()
                                saw_sentinel = True
                                break
                            batch.append(nxt)

                        def _process_and_write(
                            items: list[tuple[Any, datetime]],
                        ) -> list[tuple[Any, datetime, dict[str, Any]]]:
                            processed: list[tuple[Any, datetime, dict[str, Any]]] = []
                            spool_items: list[tuple[dict[str, Any], datetime]] = []
                            for f, ts in items:
                                ev_obj = proc.process_frame(f, received_utc=ts)
                                encoded_len = len(
                                    json.dumps(ev_obj, sort_keys=True, allow_nan=False).encode("utf-8")
                                )
                                if encoded_len > MAX_RECORD_BYTES - 512:
                                    _record_rejected_reason("oversized_event")
                                    continue
                                processed.append((f, ts, ev_obj))
                                spool_items.append((ev_obj, ts))
                            if spool_items:
                                append_records_batch(
                                    spool_dir,
                                    spool_items,
                                    min_free_bytes=min_free_bytes,
                                    max_segment_bytes=max_segment_bytes,
                                    max_pending_segments=max_pending_segments,
                                    compress_closed=compress_closed,
                                )
                            return processed

                        def _drain() -> None:
                            while True:
                                try:
                                    left = queue.get_nowait()
                                except asyncio.QueueEmpty:
                                    break
                                queue.task_done()
                                if left is None:
                                    break

                        try:
                            try:
                                async with spool_io_lock:
                                    results = await asyncio.to_thread(_process_and_write, batch)
                            except SpoolPausedError as exc:
                                paused_reason = exc.state
                                conn_stop.set()
                                stop_event.set()
                                for _ in batch:
                                    queue.task_done()
                                batch = []
                                _drain()
                                break
                            except Exception as exc:  # noqa: BLE001
                                paused_reason = f"writer_error:{type(exc).__name__}"
                                conn_stop.set()
                                stop_event.set()
                                for _ in batch:
                                    queue.task_done()
                                batch = []
                                _drain()
                                break

                            for _frame, _now, ev in results:
                                kind = str(ev["event_kind"])
                                event_counts[kind] += 1
                                if kind == "rejected_frame":
                                    _record_rejected_reason(str(ev.get("reason") or "unknown"))
                                ev_ticker = ev.get("ticker")
                                if (
                                    ev.get("resubscribe_required")
                                    and isinstance(ev_ticker, str)
                                    and ev_ticker in active_tickers
                                    and resubscribes_sent < MAX_RESUBSCRIBES_PER_CONN
                                    and not conn_stop.is_set()
                                    and not stop_event.is_set()
                                ):
                                    mono_now = time.monotonic()
                                    if mono_now - last_resubscribe.get(ev_ticker, -1e9) >= RESUBSCRIBE_COOLDOWN_S:
                                        last_resubscribe[ev_ticker] = mono_now
                                        ev_sid = ev.get("sid")
                                        sid_int = ev_sid if type(ev_sid) is int else None
                                        try:
                                            async with send_lock:
                                                if ev_ticker not in active_tickers or conn_stop.is_set():
                                                    continue
                                                valid_sid = sid_int if (sid_int is not None and sid_int in sid_info) else None
                                                siblings = (
                                                    [t for t in sid_info[valid_sid].get("tickers", []) if t in active_tickers]
                                                    if valid_sid is not None
                                                    else None
                                                )
                                                cmds = build_resubscribe_commands(
                                                    next_id,
                                                    sid=valid_sid,
                                                    ticker=ev_ticker,
                                                    tickers_for_sid=siblings,
                                                    channel="orderbook_delta",
                                                )
                                                for cmd in cmds:
                                                    if cmd.get("cmd") == "subscribe":
                                                        pending_subs[cmd["id"]] = list(cmd["params"]["market_tickers"])
                                                    await ws.send(json.dumps(cmd))
                                            resubscribes_sent += 1
                                        except websockets.exceptions.ConnectionClosed:
                                            conn_stop.set()
                        finally:
                            for _ in batch:
                                queue.task_done()

                writer_task = asyncio.create_task(_writer_loop())
                try:
                    async with send_lock:
                        init_list = sorted(active_tickers)
                        sub_cmd = build_subscribe_command(next_id(), channels, init_list)
                        pending_subs[sub_cmd["id"]] = init_list
                        await ws.send(json.dumps(sub_cmd))
                    _emit_status("running", force=True)

                    while not stop_event.is_set() and not conn_stop.is_set():
                        now_m = time.monotonic()
                        if now_m - conn_started_m >= HEALTHY_UPTIME_RESET_S:
                            backoff_s = WS_RECONNECT_POLICY["initial_backoff_s"]
                        if deadline is not None and now_m >= deadline:
                            stop_event.set()
                            break

                        # Automatic slot rotation across 15-minute boundaries.
                        if not explicit_tickers and now_m - last_discover_t >= discover_interval_s:
                            last_discover_t = now_m
                            found = set(await asyncio.to_thread(discover_open_tickers, client, max_markets))
                            if found:
                                to_add, to_remove = diff_tickers(active_tickers, found)
                                if to_add or to_remove:
                                    validate_ws_subscription(host, channels, sorted(found))
                                    async with send_lock:
                                        if to_add:
                                            add_cmd = build_subscribe_command(next_id(), channels, to_add)
                                            pending_subs[add_cmd["id"]] = list(to_add)
                                            await ws.send(json.dumps(add_cmd))
                                        if to_remove:
                                            stale_sids = _sids_for_tickers(sid_info, set(to_remove))
                                            if stale_sids:
                                                await ws.send(
                                                    json.dumps(
                                                        {
                                                            "id": next_id(),
                                                            "cmd": "unsubscribe",
                                                            "params": {"sids": stale_sids},
                                                        }
                                                    )
                                                )
                                                # Re-subscribe surviving tickers only on the channels unsubscribed.
                                                surv_by_ch: dict[str, set[str]] = {}
                                                for s in stale_sids:
                                                    meta = sid_info.get(s, {})
                                                    ch_name = meta.get("channel")
                                                    if ch_name in ALLOWED_CHANNELS:
                                                        for t in meta.get("tickers", []):
                                                            if t in found:
                                                                surv_by_ch.setdefault(ch_name, set()).add(t)
                                                for ch_name, surv_set in sorted(surv_by_ch.items()):
                                                    surv_list = sorted(surv_set)
                                                    re_cmd = build_subscribe_command(next_id(), [ch_name], surv_list)
                                                    pending_subs[re_cmd["id"]] = surv_list
                                                    await ws.send(json.dumps(re_cmd))
                                    for removed in to_remove:
                                        proc.evict_ticker(removed)
                                    active_tickers = found

                        timeout = WS_RECONNECT_POLICY["recv_timeout_s"]
                        if deadline is not None:
                            timeout = min(timeout, max(0.05, deadline - now_m))
                        try:
                            raw = await asyncio.wait_for(ws.recv(), timeout=timeout)
                        except asyncio.TimeoutError:
                            _maybe_archive()
                            _emit_status("running")
                            continue
                        except websockets.exceptions.ConnectionClosed as exc:
                            code = getattr(exc, "code", None)
                            reason = _redact_text(str(getattr(exc, "reason", "") or ""), 64)
                            last_error = f"connection_closed:{code}:{reason}" if reason else f"connection_closed:{code}"
                            break

                        raw_frames += 1
                        raw_bytes = raw.encode("utf-8") if isinstance(raw, str) else bytes(raw)
                        raw_ws_bytes += len(raw_bytes)
                        now = datetime.now(UTC)
                        if last_rec_dt is not None and now < last_rec_dt:
                            clock_backward_steps += 1
                            now = last_rec_dt
                        last_rec_dt = now

                        try:
                            frame = json.loads(raw_bytes.decode("utf-8"))
                        except (UnicodeDecodeError, json.JSONDecodeError):
                            _record_rejected_reason("invalid_json")
                            continue

                        if isinstance(frame, dict) and frame.get("type") in (
                            "subscribed",
                            "unsubscribed",
                            "ok",
                            "error",
                        ):
                            cmd_id = frame.get("id")
                            exact_bound = (
                                pending_subs.get(cmd_id)
                                if (frame.get("type") == "subscribed" and type(cmd_id) is int)
                                else None
                            )
                            _handle_control_frame(
                                frame,
                                sid_info,
                                control_acks,
                                control_errors,
                                default_tickers=exact_bound if exact_bound is not None else sorted(active_tickers),
                                proc=proc,
                            )
                            continue

                        try:
                            queue.put_nowait((frame, now))
                            if queue.qsize() > max_queue_depth:
                                max_queue_depth = queue.qsize()
                        except asyncio.QueueFull:
                            paused_reason = "writer_queue_full"
                            stop_event.set()
                            break

                        _maybe_archive()
                        _emit_status("running")
                except asyncio.CancelledError:
                    writer_task.cancel()
                    await asyncio.gather(writer_task, return_exceptions=True)
                    raise
                finally:
                    conn_stop.set()
                    if not writer_task.done():
                        try:
                            queue.put_nowait(None)
                        except asyncio.QueueFull:
                            writer_task.cancel()
                        await asyncio.gather(writer_task, return_exceptions=True)
        except Exception as exc:  # noqa: BLE001
            status = getattr(exc, "status_code", None)
            err_name = type(exc).__name__
            if not _REDACT_SAFE_NAME.fullmatch(err_name):
                err_name = "error"
            last_error = f"{err_name}:{status}" if type(status) is int else err_name
            _emit_status("reconnecting", force=True)

    if archive_task is not None and not archive_task.done():
        await asyncio.gather(archive_task, return_exceptions=True)

    try:
        async with spool_io_lock:
            await asyncio.to_thread(close_active_segment, spool_dir, compress_closed=compress_closed)
    except SpoolPausedError as exc:
        paused_reason = paused_reason or exc.state
    except (OSError, ValueError) as exc:
        last_error = f"close_error:{type(exc).__name__}"
    if archive_root is not None:
        await _run_archive_job()
    verification = verify_spool(spool_dir, archive_root=archive_root if last_archive_state == "ok" else None)
    spool_bytes = _dir_regular_bytes(spool_dir)
    elapsed_s = max(time.monotonic() - t0, 1e-6)
    final_state = "paused" if paused_reason else "stopped"
    _emit_status(final_state, force=True)

    return {
        "schema": "btc15.ws.collector.summary.v1",
        "state": final_state,
        "started_utc": started_utc,
        "ended_utc": datetime.now(UTC).isoformat(),
        "elapsed_seconds": round(elapsed_s, 3),
        "host": host,
        "path": WS_PATH,
        "channels": list(channels),
        "active_tickers": sorted(active_tickers),
        "compress_closed": compress_closed,
        "raw_frames": raw_frames,
        "raw_ws_bytes": raw_ws_bytes,
        "snapshots": event_counts["orderbook_snapshot"],
        "deltas": event_counts["orderbook_delta"],
        "ticker_events": event_counts["ticker"],
        "sequence_gaps": proc.gaps_detected,
        "resets": proc.resets_recorded,
        "reconnects": reconnects,
        "rejected_frames": proc.rejected_frames,
        "rejected_reasons": dict(rejected_reasons),
        "max_queue_depth": max_queue_depth,
        "paused_reason": paused_reason,
        "last_error": last_error,
        "last_archive_state": last_archive_state,
        "spool_ok": verification["ok"],
        "spool_errors": verification["errors"],
        "spool_closed_segments": verification["closed_segments"],
        "spool_bytes": spool_bytes,
        "bytes_per_second": round(spool_bytes / elapsed_s, 2),
        "est_bytes_per_day": round((spool_bytes / elapsed_s) * 86400),
        "approved_for_execution": False,
    }


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--host", default=DEFAULT_WS_HOST)
    ap.add_argument("--tickers", nargs="*", default=None, help="Explicit KXBTC15M tickers (disables rotation)")
    ap.add_argument("--max-markets", type=int, default=3)
    ap.add_argument("--duration-seconds", type=float, default=0.0, help="0 = run until SIGINT/SIGTERM")
    ap.add_argument("--spool-dir", type=Path, default=DEFAULT_COLLECTOR_SPOOL)
    ap.add_argument("--min-free-bytes", type=int, default=DEFAULT_MIN_FREE_BYTES)
    ap.add_argument("--max-segment-bytes", type=int, default=DEFAULT_MAX_SEGMENT_BYTES)
    ap.add_argument("--max-pending-segments", type=int, default=DEFAULT_COLLECTOR_PENDING_SEGMENTS)
    ap.add_argument("--discover-interval-seconds", type=float, default=DEFAULT_DISCOVER_INTERVAL_S)
    ap.add_argument("--archive-root", type=Path, default=None)
    ap.add_argument("--archive-interval-seconds", type=float, default=DEFAULT_ARCHIVE_INTERVAL_S)
    ap.add_argument("--no-compress", action="store_true", help="Disable gzip-6 closed-segment compression")
    ap.add_argument("--summary-out", type=Path, default=None)
    args = ap.parse_args(argv)

    client = KalshiClient()
    if not client.authenticated:
        print(json.dumps({"error": "kalshi_auth_missing", "approved_for_execution": False}, indent=2))
        return 1

    summary = asyncio.run(
        run_collector(
            host=args.host,
            channels=list(DEFAULT_CHANNELS),
            spool_dir=args.spool_dir,
            client=client,
            duration_seconds=args.duration_seconds,
            max_markets=max(1, args.max_markets),
            explicit_tickers=list(args.tickers) if args.tickers else None,
            min_free_bytes=max(0, args.min_free_bytes),
            max_segment_bytes=max(1024, args.max_segment_bytes),
            max_pending_segments=max(1, args.max_pending_segments),
            discover_interval_s=max(5.0, args.discover_interval_seconds),
            archive_root=args.archive_root,
            archive_interval_s=max(10.0, args.archive_interval_seconds),
            compress_closed=not args.no_compress,
        )
    )
    if args.summary_out is not None:
        _write_private_json(args.summary_out, summary)
    print(json.dumps(summary, indent=2, sort_keys=True, allow_nan=False))
    return 0 if summary["spool_ok"] and summary["paused_reason"] is None else 1


if __name__ == "__main__":
    raise SystemExit(main())
