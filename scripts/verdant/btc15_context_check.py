#!/usr/bin/env python3
"""Offline CLI for Stage 5 versioned BTC15 context feed checks & purged splits.

Subcommands:
  check-schedule  - Check UTC-boundary slot alignment without stacking delayed jobs
  benchmark-feeds - Compare full vs reduced feature sets on an offline JSON snapshot array

Read-only / offline only; never modifies LaunchAgents, 24h workflows, or live orders.
"""

from __future__ import annotations

import argparse
import json
import os
import stat
import sys
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[2]
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

from kxbtc15m_context_feed import benchmark_reduced_feeds, evaluate_utc_schedule

MAX_INPUT_BYTES = 16 * 1024 * 1024


def _reject_constant(token: str):
    raise ValueError(f"nonfinite_json_constant:{token}")


def _read_json_list(path: Path) -> list[dict]:
    fd = os.open(path, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK)
    with os.fdopen(fd, "rb") as stream:
        st = os.fstat(fd)
        if not stat.S_ISREG(st.st_mode):
            raise FileNotFoundError("input_not_regular_file")
        if st.st_size > MAX_INPUT_BYTES:
            raise ValueError("input_too_large")
        raw = stream.read(MAX_INPUT_BYTES + 1)
    if len(raw) > MAX_INPUT_BYTES:
        raise ValueError("input_too_large")
    data = json.loads(raw.decode("utf-8"), parse_constant=_reject_constant)
    if not isinstance(data, list) or not all(isinstance(x, dict) for x in data):
        raise ValueError("expected_json_array_of_objects")
    return data


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__)
    sub = ap.add_subparsers(dest="command", required=True)

    p_sc = sub.add_parser("check-schedule", help="Evaluate UTC-boundary slot eligibility")
    p_sc.add_argument("--now", required=True)
    p_sc.add_argument("--interval-seconds", type=int, default=900)
    p_sc.add_argument("--in-flight-slot", default=None)
    p_sc.add_argument("--last-completed-slot", default=None)

    p_bf = sub.add_parser("benchmark-feeds", help="Compare full vs reduced feature feeds")
    p_bf.add_argument("--input", type=Path, required=True)
    p_bf.add_argument("--full-features", required=True, help="Comma-separated feature names")
    p_bf.add_argument("--reduced-features", required=True, help="Comma-separated feature names")

    args = ap.parse_args(argv)
    if args.command == "check-schedule":
        res = evaluate_utc_schedule(
            args.now,
            args.interval_seconds,
            in_flight_slot=args.in_flight_slot,
            last_completed_slot=args.last_completed_slot,
        )
        print(json.dumps(res, indent=2, allow_nan=False))
        return 0
    if args.command == "benchmark-feeds":
        snaps = _read_json_list(args.input)
        full = [x.strip() for x in args.full_features.split(",") if x.strip()]
        reduced = [x.strip() for x in args.reduced_features.split(",") if x.strip()]
        res = benchmark_reduced_feeds(snaps, full_features=full, reduced_features=reduced)
        print(json.dumps(res, indent=2, allow_nan=False))
        return 0
    return 2


if __name__ == "__main__":
    raise SystemExit(main())
