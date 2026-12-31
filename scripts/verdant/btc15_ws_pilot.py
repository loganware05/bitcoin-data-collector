#!/usr/bin/env python3
"""Bounded, read-only live Kalshi WebSocket v2 pilot runner (Issue #90).

Connects strictly to allowlisted Kalshi WS v2 public market-data channels
(`orderbook_delta`, `ticker`) for open KXBTC15M markets, records ordered events
into a private Stage 3 local spool, measures real bytes/second & bytes/day, and
evaluates 1-second displayed fillability VWAP via `BookStreamProcessor.estimate_fill`.

Safety invariants:
- Read-only market data only (zero `fill`, order, or private channels).
- Never prints API keys, private key paths, signatures, or auth headers.
- Hard duration cap: 1 <= duration_seconds <= 3600.
- `approved_for_execution` is always `false`.
- Does not touch live monitor, LaunchAgents, paper clocks, or external SSD.
"""

from __future__ import annotations

import argparse
import asyncio
import gzip
import inspect
import json
import math
import os
import re
import secrets
import stat
import sys
import time
from collections import Counter
from collections.abc import Callable
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

REPO_ROOT = Path(__file__).resolve().parents[2]
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

from kalshi_client import KalshiClient
from kxbtc15m_spool import (
    DEFAULT_MIN_FREE_BYTES,
    MAX_RECORD_BYTES,
    SpoolPausedError,
    _ensure_private_dir,
    _fsync_dir,
    append_records_batch,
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

DEFAULT_WS_HOST = "api.elections.kalshi.com"
DEFAULT_PILOT_SPOOL = Path.home() / ".local" / "share" / "verdant-btc-kalshi" / "ws_pilot_spool"
DEFAULT_CHANNELS = ("orderbook_delta", "ticker")
MIN_DURATION_S = 1.0
MAX_DURATION_S = 3600.0
MAX_RESUBSCRIBES = 5
MAX_REJECTED_SHAPES = 10
MAX_WRITER_QUEUE = 50000
WRITER_BATCH_SIZE = 250
WRITER_BATCH_WAIT_S = 0.05
GZIP_MEASURE_CAP_BYTES = 64 * 1024 * 1024
RESUBSCRIBE_COOLDOWN_S = 5.0
CONTROL_FRAME_TYPES = frozenset({"subscribed", "unsubscribed", "ok", "error"})
SAMPLE_QUANTITIES = (1, 5, 10)
SAMPLE_OFFSETS_S = (1.0, 15.0, 30.0)
_REDACT_RE = re.compile(r"KALSHI-ACCESS-[A-Z-]+(?:\s*[:=]\s*\S+)?", re.I)


def _redact_text(text: str, limit: int = 120) -> str:
    return _REDACT_RE.sub("[REDACTED]", text)[:limit]


def validate_duration_seconds(duration_seconds: float) -> float:
    if isinstance(duration_seconds, bool) or not math.isfinite(duration_seconds):
        raise ValueError("duration_seconds must be finite")
    d = float(duration_seconds)
    if d < MIN_DURATION_S or d > MAX_DURATION_S:
        raise ValueError(f"duration_seconds must be in [{MIN_DURATION_S}, {MAX_DURATION_S}]")
    return d


def ws_headers_kwarg(connect_fn: Callable[..., Any], headers: dict[str, str]) -> dict[str, Any]:
    """Return `additional_headers` (websockets>=14) or `extra_headers` (websockets<=13)."""
    params = inspect.signature(connect_fn).parameters
    if "additional_headers" in params:
        return {"additional_headers": headers}
    if "extra_headers" in params:
        return {"extra_headers": headers}
    raise RuntimeError("websockets connect() does not expose a header parameter")


def build_subscribe_command(cmd_id: int, channels: list[str], tickers: list[str]) -> dict[str, Any]:
    return {
        "id": int(cmd_id),
        "cmd": "subscribe",
        "params": {
            "channels": list(channels),
            "market_tickers": list(tickers),
        },
    }


def build_resubscribe_commands(
    next_id: Callable[[], int],
    *,
    sid: int | None,
    ticker: str,
    tickers_for_sid: list[str] | None = None,
    channel: str = "orderbook_delta",
) -> list[dict[str, Any]]:
    """Build unsubscribe (when `sid` is known) + subscribe commands preserving sibling tickers."""
    cmds: list[dict[str, Any]] = []
    if type(sid) is int and sid >= 0:
        cmds.append({"id": next_id(), "cmd": "unsubscribe", "params": {"sids": [sid]}})
    target_tickers = sorted(set(tickers_for_sid) | {ticker}) if tickers_for_sid else [ticker]
    cmds.append(build_subscribe_command(next_id(), [channel], target_tickers))
    return cmds


def sanitize_frame_shape(frame: Any) -> dict[str, Any]:
    """Extract only key names and value type names (no values/secrets) for diagnostics."""
    if not isinstance(frame, dict):
        return {"frame_type": type(frame).__name__}
    msg = frame.get("msg")
    msg_shape: dict[str, str] | None = None
    if isinstance(msg, dict):
        msg_shape = {}
        for raw_key in sorted(msg, key=lambda k: str(k)):
            v = msg[raw_key]
            label = str(raw_key)[:48]
            if isinstance(v, list):
                inner = type(v[0]).__name__ if v else "empty"
                if v and isinstance(v[0], list):
                    elem_types = ",".join(type(x).__name__ for x in v[0][:4])
                    inner = f"list[{elem_types}]"
                msg_shape[label] = f"list({len(v)}):{inner}"
            else:
                msg_shape[label] = type(v).__name__
    msg_type = frame.get("type")
    return {
        "type": str(msg_type)[:48] if msg_type is not None else None,
        "frame_keys": sorted(str(k)[:48] for k in frame),
        "msg_shape": msg_shape,
    }


def _handle_control_frame(
    frame: dict[str, Any],
    sid_info: dict[int, dict[str, Any]],
    control_acks: Counter[str],
    control_errors: list[dict[str, Any]],
    *,
    default_tickers: list[str] | None = None,
    proc: BookStreamProcessor | None = None,
) -> bool:
    """Process WS v2 control frames. Returns True if frame was a control frame."""
    msg_type = frame.get("type")
    if msg_type not in CONTROL_FRAME_TYPES:
        return False
    control_acks[str(msg_type)] += 1
    msg = frame.get("msg")
    if msg_type == "subscribed" and isinstance(msg, dict):
        sid = msg.get("sid")
        ch = msg.get("channel")
        if type(sid) is int and sid >= 0 and isinstance(ch, str):
            raw_mt = msg.get("market_tickers")
            bound = (
                [t for t in raw_mt if isinstance(t, str)]
                if isinstance(raw_mt, list)
                else list(default_tickers or [])
            )
            sid_info[sid] = {"channel": ch[:48], "tickers": bound}
    elif msg_type == "unsubscribed":
        sid = frame.get("sid")
        if type(sid) is int:
            sid_info.pop(sid, None)
            if proc is not None:
                proc.reset_sid(sid)
    elif msg_type == "error" and len(control_errors) < 10:
        err_entry: dict[str, Any] = {"id": frame.get("id") if type(frame.get("id")) is int else None}
        if isinstance(msg, dict):
            code = msg.get("code")
            if type(code) is int or isinstance(code, str):
                err_entry["code"] = str(code)[:32]
            err_msg = msg.get("msg")
            if isinstance(err_msg, str):
                err_entry["msg"] = _redact_text(err_msg, 120)
        control_errors.append(err_entry)
    return True


def _ensure_private_spool_dir(spool_dir: Path) -> Path:
    _ensure_private_dir(spool_dir)
    return spool_dir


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


def _measure_gzip_bytes(root: Path, *, max_bytes: int = GZIP_MEASURE_CAP_BYTES) -> tuple[int, int]:
    """Return `(raw_jsonl_bytes, gzip6_bytes)` across regular `.jsonl` segments (bounded, no-follow)."""
    raw_total = 0
    gz_total = 0
    done = False
    for dp, _, fns in os.walk(root, followlinks=False):
        if done:
            break
        for fn in sorted(fns):
            if not fn.endswith(".jsonl"):
                continue
            fp = Path(dp) / fn
            try:
                fd = os.open(fp, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK)
            except OSError:
                continue
            with os.fdopen(fd, "rb") as stream:
                fst = os.fstat(fd)
                if not stat.S_ISREG(fst.st_mode) or fst.st_uid != os.getuid():
                    continue
                if raw_total + fst.st_size > max_bytes:
                    done = True
                    break
                data = stream.read(max_bytes - raw_total + 1)
                if len(data) > max_bytes - raw_total:
                    done = True
                    break
            raw_total += len(data)
            gz_total += len(gzip.compress(data, compresslevel=6))
    return raw_total, gz_total


def _fillability_samples(
    proc: BookStreamProcessor,
    first_snapshot_utc: dict[str, datetime],
    last_event_utc: dict[str, datetime],
) -> dict[str, list[dict[str, Any]]]:
    out: dict[str, list[dict[str, Any]]] = {}
    for ticker, first_dt in sorted(first_snapshot_utc.items()):
        last_dt = last_event_utc.get(ticker, first_dt)
        targets: list[tuple[str, datetime]] = []
        for off_s in SAMPLE_OFFSETS_S:
            t = first_dt + timedelta(seconds=off_s)
            if t <= last_dt:
                targets.append((f"+{int(off_s)}s", t))
        if not targets or targets[-1][1] != last_dt:
            targets.append(("last_ts", last_dt))
        rows: list[dict[str, Any]] = []
        for label, ts in targets:
            for side in ("YES", "NO"):
                for qty in SAMPLE_QUANTITIES:
                    res = proc.estimate_fill(ticker, side, qty, at_ts=ts)
                    rows.append(
                        {
                            "label": label,
                            "at_utc": ts.isoformat(),
                            "side": side,
                            "qty": qty,
                            **res,
                        }
                    )
        out[ticker] = rows
    return out


def discover_open_tickers(client: KalshiClient, max_markets: int) -> list[str]:
    res = client.fetch_kxbtc15m_markets()
    if not res.api_available or not res.markets:
        return []
    candidates = sorted({m.ticker for m in res.markets if isinstance(m.ticker, str) and m.ticker.startswith("KXBTC15M-")})
    return candidates[: max(1, int(max_markets))]


def _write_private_json(path: Path, payload: dict[str, Any]) -> None:
    path.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
    if path.parent.is_symlink():
        raise ValueError("unsafe_summary_parent")
    tmp = path.parent / f".{path.name}.tmp.{os.getpid()}.{secrets.token_hex(8)}"
    data = (json.dumps(payload, indent=2, sort_keys=True, allow_nan=False) + "\n").encode("utf-8")
    fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW, 0o600)
    try:
        with os.fdopen(fd, "wb") as stream:
            stream.write(data)
            stream.flush()
            os.fsync(fd)
        os.replace(tmp, path)
        _fsync_dir(path.parent)
    finally:
        tmp.unlink(missing_ok=True)


async def run_pilot(
    *,
    host: str,
    tickers: list[str],
    channels: list[str],
    duration_seconds: float,
    spool_dir: Path,
    min_free_bytes: int,
    client: KalshiClient,
) -> dict[str, Any]:
    import websockets

    duration_s = validate_duration_seconds(duration_seconds)
    validate_ws_subscription(host, channels, tickers)
    if any(ch not in ALLOWED_CHANNELS for ch in channels):
        raise ValueError("disallowed_ws_channel")
    if not client.authenticated:
        raise RuntimeError("kalshi_auth_missing")

    _ensure_private_spool_dir(spool_dir)
    proc = BookStreamProcessor()
    sid_info: dict[int, dict[str, Any]] = {}
    control_acks: Counter[str] = Counter()
    control_errors: list[dict[str, Any]] = []
    event_counts: Counter[str] = Counter()
    rejected_reasons: Counter[str] = Counter()
    rejected_shapes: dict[str, dict[str, Any]] = {}
    first_snapshot_utc: dict[str, datetime] = {}
    last_event_utc: dict[str, datetime] = {}
    last_resubscribe: dict[str, float] = {}
    resubscribes_sent = 0
    cmd_seq = 0
    raw_frames = 0
    raw_ws_bytes = 0
    clock_backward_steps = 0
    last_rec_dt: datetime | None = None
    paused_reason: str | None = None
    ws_error: str | None = None
    close_code: int | None = None
    close_reason: str | None = None
    max_queue_depth = 0
    writer_queue_full = False
    writer_drain_s = 0.0

    def next_id() -> int:
        nonlocal cmd_seq
        cmd_seq += 1
        return cmd_seq

    uri = f"wss://{host}{WS_PATH}"
    headers = client._auth_headers(method="GET", path=WS_PATH)
    hdr_kwarg = ws_headers_kwarg(websockets.connect, headers)

    t0 = time.monotonic()
    deadline = t0 + duration_s
    started_utc = datetime.now(UTC).isoformat()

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
            queue: asyncio.Queue[tuple[Any, datetime] | None] = asyncio.Queue(maxsize=MAX_WRITER_QUEUE)
            send_lock = asyncio.Lock()
            stop_receiving = asyncio.Event()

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
                            encoded_len = len(json.dumps(ev_obj, sort_keys=True, allow_nan=False).encode("utf-8"))
                            if encoded_len > MAX_RECORD_BYTES - 512:
                                rejected_reasons["oversized_event"] += 1
                                continue
                            processed.append((f, ts, ev_obj))
                            spool_items.append((ev_obj, ts))
                        if spool_items:
                            append_records_batch(spool_dir, spool_items, min_free_bytes=min_free_bytes)
                        return processed

                    def _drain_remaining_queue() -> None:
                        while True:
                            try:
                                leftover = queue.get_nowait()
                            except asyncio.QueueEmpty:
                                break
                            queue.task_done()
                            if leftover is None:
                                break

                    try:
                        try:
                            results = await asyncio.to_thread(_process_and_write, batch)
                        except SpoolPausedError as exc:
                            paused_reason = exc.state
                            stop_receiving.set()
                            for _ in batch:
                                queue.task_done()
                            batch = []
                            _drain_remaining_queue()
                            break
                        except Exception as exc:  # noqa: BLE001
                            paused_reason = f"writer_error:{type(exc).__name__}"
                            stop_receiving.set()
                            for _ in batch:
                                queue.task_done()
                            batch = []
                            _drain_remaining_queue()
                            break

                        for frame, now, ev in results:
                            kind = str(ev["event_kind"])
                            event_counts[kind] += 1
                            ev_ticker = ev.get("ticker")
                            if isinstance(ev_ticker, str):
                                if kind == "orderbook_snapshot" and ev_ticker not in first_snapshot_utc:
                                    first_snapshot_utc[ev_ticker] = now
                                if ev.get("baseline_established"):
                                    last_event_utc[ev_ticker] = now

                            if kind == "rejected_frame":
                                reason = str(ev.get("reason") or "unknown")
                                rejected_reasons[reason] += 1
                                shape_key = (
                                    f"{reason}:{frame.get('type') if isinstance(frame, dict) else type(frame).__name__}"
                                )
                                if shape_key not in rejected_shapes and len(rejected_shapes) < MAX_REJECTED_SHAPES:
                                    rejected_shapes[shape_key] = sanitize_frame_shape(frame)

                            if (
                                ev.get("resubscribe_required")
                                and isinstance(ev_ticker, str)
                                and resubscribes_sent < MAX_RESUBSCRIBES
                                and not stop_receiving.is_set()
                            ):
                                mono_now = time.monotonic()
                                if mono_now - last_resubscribe.get(ev_ticker, -1e9) >= RESUBSCRIBE_COOLDOWN_S:
                                    last_resubscribe[ev_ticker] = mono_now
                                    ev_sid = ev.get("sid")
                                    sid_int = ev_sid if type(ev_sid) is int else None
                                    siblings = (
                                        sid_info.get(sid_int, {}).get("tickers")
                                        if sid_int is not None
                                        else None
                                    )
                                    cmds = build_resubscribe_commands(
                                        next_id,
                                        sid=sid_int,
                                        ticker=ev_ticker,
                                        tickers_for_sid=siblings,
                                        channel="orderbook_delta",
                                    )
                                    try:
                                        async with send_lock:
                                            for cmd in cmds:
                                                await ws.send(json.dumps(cmd))
                                        resubscribes_sent += 1
                                    except websockets.exceptions.ConnectionClosed:
                                        stop_receiving.set()
                    finally:
                        for _ in batch:
                            queue.task_done()

            writer_task = asyncio.create_task(_writer_loop())
            try:
                async with send_lock:
                    sub_cmd = build_subscribe_command(next_id(), channels, tickers)
                    await ws.send(json.dumps(sub_cmd))

                while not stop_receiving.is_set():
                    remaining = deadline - time.monotonic()
                    if remaining <= 0:
                        break
                    timeout = min(remaining, WS_RECONNECT_POLICY["recv_timeout_s"])
                    try:
                        raw = await asyncio.wait_for(ws.recv(), timeout=timeout)
                    except asyncio.TimeoutError:
                        if time.monotonic() >= deadline:
                            break
                        continue
                    except websockets.exceptions.ConnectionClosed as exc:
                        ws_error = "connection_closed"
                        close_code = getattr(exc, "code", None)
                        raw_reason = getattr(exc, "reason", None)
                        close_reason = _redact_text(str(raw_reason), 120) if raw_reason else None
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
                        rejected_reasons["invalid_json"] += 1
                        continue

                    if isinstance(frame, dict) and _handle_control_frame(
                        frame,
                        sid_info,
                        control_acks,
                        control_errors,
                        default_tickers=tickers,
                        proc=proc,
                    ):
                        continue

                    try:
                        queue.put_nowait((frame, now))
                        if queue.qsize() > max_queue_depth:
                            max_queue_depth = queue.qsize()
                    except asyncio.QueueFull:
                        writer_queue_full = True
                        paused_reason = "writer_queue_full"
                        break
            except asyncio.CancelledError:
                writer_task.cancel()
                await asyncio.gather(writer_task, return_exceptions=True)
                raise
            finally:
                stop_receiving.set()
                drain_t0 = time.monotonic()
                if not writer_task.done():
                    try:
                        queue.put_nowait(None)
                    except asyncio.QueueFull:
                        writer_task.cancel()
                    await asyncio.gather(writer_task, return_exceptions=True)
                writer_drain_s = time.monotonic() - drain_t0
    except Exception as exc:  # noqa: BLE001
        status = getattr(exc, "status_code", None)
        if type(status) is int:
            ws_error = f"{type(exc).__name__}:{status}"
        else:
            ws_error = type(exc).__name__

    elapsed_s = max(time.monotonic() - t0, 1e-6)
    ended_utc = datetime.now(UTC).isoformat()

    try:
        close_active_segment(spool_dir)
    except SpoolPausedError as exc:
        paused_reason = paused_reason or exc.state
    verification = verify_spool(spool_dir)
    spool_bytes = _dir_regular_bytes(spool_dir)
    gz_raw_bytes, gz_bytes = _measure_gzip_bytes(spool_dir)
    gz_ratio = round(gz_raw_bytes / gz_bytes, 2) if gz_bytes > 0 else None
    bps = spool_bytes / elapsed_s
    raw_bps = raw_ws_bytes / elapsed_s
    est_gz_day = round((gz_bytes / gz_raw_bytes) * bps * 86400) if gz_raw_bytes > 0 else None
    est_gz_hour = round((gz_bytes / gz_raw_bytes) * bps * 3600) if gz_raw_bytes > 0 else None

    last_book_top: dict[str, Any] = {}
    for tk, last_dt in sorted(last_event_utc.items()):
        snap = proc.book_at_or_before(tk, last_dt)
        if snap is not None:
            last_book_top[tk] = {
                "seq": snap["seq"],
                "yes_levels": len(snap["yes_bids"]),
                "no_levels": len(snap["no_bids"]),
                "top": snap["top"],
            }

    summary: dict[str, Any] = {
        "schema": "btc15.ws.pilot.summary.v1",
        "started_utc": started_utc,
        "ended_utc": ended_utc,
        "host": host,
        "path": WS_PATH,
        "channels": list(channels),
        "tickers": list(tickers),
        "requested_duration_seconds": duration_s,
        "elapsed_seconds": round(elapsed_s, 3),
        "raw_frames": raw_frames,
        "raw_ws_bytes": raw_ws_bytes,
        "raw_bytes_per_second": round(raw_bps, 2),
        "max_queue_depth": max_queue_depth,
        "writer_queue_full": writer_queue_full,
        "writer_drain_seconds": round(writer_drain_s, 3),
        "control_acks": dict(control_acks),
        "control_errors": control_errors,
        "snapshots": event_counts["orderbook_snapshot"],
        "deltas": event_counts["orderbook_delta"],
        "tickers_events": event_counts["ticker"],
        "sequence_gaps": proc.gaps_detected,
        "resets": proc.resets_recorded,
        "resubscribes_sent": resubscribes_sent,
        "rejected_frames": proc.rejected_frames,
        "rejected_reasons": dict(rejected_reasons),
        "rejected_shapes": rejected_shapes,
        "event_counts": dict(event_counts),
        "clock_backward_steps": clock_backward_steps,
        "paused_reason": paused_reason,
        "ws_error": ws_error,
        "close_code": close_code,
        "close_reason": close_reason,
        "spool_ok": verification["ok"],
        "spool_errors": verification["errors"],
        "spool_closed_segments": verification["closed_segments"],
        "spool_bytes": spool_bytes,
        "gzip_bytes": gz_bytes,
        "gzip_ratio": gz_ratio,
        "bytes_per_second": round(bps, 2),
        "est_bytes_per_hour": round(bps * 3600),
        "est_bytes_per_day": round(bps * 86400),
        "est_gzip_bytes_per_hour": est_gz_hour,
        "est_gzip_bytes_per_day": est_gz_day,
        "last_book_top": last_book_top,
        "fillability_samples": _fillability_samples(proc, first_snapshot_utc, last_event_utc),
        "approved_for_execution": False,
    }
    return summary


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--host", default=DEFAULT_WS_HOST)
    ap.add_argument("--tickers", nargs="*", default=None, help="Explicit KXBTC15M tickers")
    ap.add_argument("--max-markets", type=int, default=3)
    ap.add_argument("--duration-seconds", type=float, default=90.0)
    ap.add_argument("--spool-dir", type=Path, default=DEFAULT_PILOT_SPOOL)
    ap.add_argument("--min-free-bytes", type=int, default=DEFAULT_MIN_FREE_BYTES)
    ap.add_argument("--summary-out", type=Path, default=None)
    args = ap.parse_args(argv)

    duration_s = validate_duration_seconds(args.duration_seconds)
    client = KalshiClient()
    if not client.authenticated:
        print(json.dumps({"error": "kalshi_auth_missing", "approved_for_execution": False}, indent=2))
        return 1

    tickers = list(args.tickers) if args.tickers else discover_open_tickers(client, args.max_markets)
    if not tickers:
        print(json.dumps({"error": "no_open_kxbtc15m_markets", "approved_for_execution": False}, indent=2))
        return 1

    validate_ws_subscription(args.host, DEFAULT_CHANNELS, tickers)

    summary = asyncio.run(
        run_pilot(
            host=args.host,
            tickers=tickers,
            channels=list(DEFAULT_CHANNELS),
            duration_seconds=duration_s,
            spool_dir=args.spool_dir,
            min_free_bytes=max(0, args.min_free_bytes),
            client=client,
        )
    )
    if args.summary_out is not None:
        _write_private_json(args.summary_out, summary)
    print(json.dumps(summary, indent=2, sort_keys=True, allow_nan=False))
    return 0 if summary["spool_ok"] and summary["ws_error"] is None else 1


if __name__ == "__main__":
    raise SystemExit(main())
