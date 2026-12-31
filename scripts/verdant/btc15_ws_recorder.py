#!/usr/bin/env python3
"""Offline CLI for Stage 4 sequenced Kalshi WS v2 order-book replay & storage sizing.

Subcommands:
  replay-check    - Replay captured WS JSONL into a Stage 3 spool and report continuity
  measure-storage - Estimate bytes/hour and bytes/day from captured WS JSONL

Read-only / offline only; never opens live trading sockets or modifies LaunchAgents.
"""

from __future__ import annotations

import argparse
import json
import math
import os
import stat
import sys
import tempfile
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[2]
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

from kxbtc15m_spool import DEFAULT_MIN_FREE_BYTES, MAX_RECORD_BYTES, close_active_segment
from kxbtc15m_ws_recorder import BookStreamProcessor, record_frame_to_spool

_GAP_KINDS = frozenset({"sequence_gap", "delta_before_snapshot"})
_RESET_KINDS = frozenset(
    {
        "connection_reset",
        "missing_monitor_marker",
        "ticker_mismatch",
        "ticker_switched",
        "stale_snapshot_seq",
        "crossed_book",
        "negative_level_size",
        "invalid_side",
        "invalid_delta",
    }
)


def _replay(input_jsonl: Path, spool_dir: Path, *, min_free_bytes: int) -> dict:
    proc = BookStreamProcessor()
    snapshots = 0
    deltas = 0
    tickers = 0
    gaps = 0
    resets = 0
    fd = os.open(input_jsonl, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK)
    with os.fdopen(fd, "rb") as stream:
        st = os.fstat(fd)
        if not stat.S_ISREG(st.st_mode):
            raise FileNotFoundError("input_not_regular_file")
        while True:
            raw_line = stream.readline(MAX_RECORD_BYTES + 1)
            if not raw_line:
                break
            if len(raw_line) > MAX_RECORD_BYTES:
                raise ValueError("input_line_too_large")
            if not raw_line.strip():
                continue
            envelope = json.loads(raw_line.decode("utf-8"))
            frame = envelope["frame"]
            received = envelope["received_utc"]
            offset = envelope.get("clock_offset_s")
            ev = record_frame_to_spool(
                proc,
                spool_dir,
                frame,
                received_utc=received,
                clock_offset_s=offset,
                min_free_bytes=min_free_bytes,
            )
            kind = ev["event_kind"]
            if kind == "orderbook_snapshot":
                snapshots += 1
            elif kind == "orderbook_delta":
                deltas += 1
            elif kind == "ticker":
                tickers += 1
            elif kind in _GAP_KINDS:
                gaps += 1
            elif kind in _RESET_KINDS:
                resets += 1
    close_active_segment(spool_dir)
    total_bytes = 0
    for dp, _, fns in os.walk(spool_dir, followlinks=False):
        for fn in fns:
            fp = Path(dp) / fn
            try:
                fst = os.lstat(fp)
            except OSError:
                continue
            if stat.S_ISREG(fst.st_mode):
                total_bytes += fst.st_size
    return {
        "events_processed": proc.events_processed,
        "snapshots": snapshots,
        "deltas": deltas,
        "tickers": tickers,
        "sequence_gaps": gaps,
        "resets": resets,
        "rejected_frames": proc.rejected_frames,
        "spool_bytes": total_bytes,
        "approved_for_execution": False,
    }


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__)
    sub = ap.add_subparsers(dest="command", required=True)

    p_rep = sub.add_parser("replay-check", help="Replay WS JSONL into a Stage 3 spool")
    p_rep.add_argument("--input", type=Path, required=True)
    p_rep.add_argument("--spool-dir", type=Path, required=True)
    p_rep.add_argument("--min-free-bytes", type=int, default=DEFAULT_MIN_FREE_BYTES)

    p_ms = sub.add_parser("measure-storage", help="Estimate hourly/daily storage from WS JSONL")
    p_ms.add_argument("--input", type=Path, required=True)
    p_ms.add_argument("--duration-seconds", type=float, required=True)
    p_ms.add_argument("--min-free-bytes", type=int, default=DEFAULT_MIN_FREE_BYTES)

    args = ap.parse_args(argv)
    if args.command == "replay-check":
        res = _replay(args.input, args.spool_dir, min_free_bytes=max(0, args.min_free_bytes))
        print(json.dumps(res, indent=2))
        return 0
    if args.command == "measure-storage":
        if not math.isfinite(args.duration_seconds) or args.duration_seconds <= 0:
            raise ValueError("duration_seconds must be finite and > 0")
        with tempfile.TemporaryDirectory(prefix="btc15-ws-size-") as tmp:
            res = _replay(
                args.input,
                Path(tmp).resolve() / "spool",
                min_free_bytes=max(0, args.min_free_bytes),
            )
        bps = res["spool_bytes"] / args.duration_seconds
        res["bytes_per_second"] = round(bps, 2)
        res["est_bytes_per_hour"] = round(bps * 3600)
        res["est_bytes_per_day"] = round(bps * 86400)
        print(json.dumps(res, indent=2))
        return 0
    return 2


if __name__ == "__main__":
    raise SystemExit(main())
