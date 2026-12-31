#!/usr/bin/env python3
"""Offline CLI for Stage 3 local UTC-partitioned BTC15 spool & verified archival.

Subcommands:
  status        - Read spool health, sequence, disk reserve, and pending count
  archive       - Copy closed segments to archive root with SHA-256 read-back verify
  verify        - Verify SHA-256 manifests for local (and optional archived) segments
  export-compat - Export compatibility flat tick files for dashboard/reader migration
  benchmark     - Synthetic write/read benchmark in an isolated temp directory

Never deletes local or historical files automatically; never places live orders.
"""

from __future__ import annotations

import argparse
import json
import sys
import tempfile
import time
from datetime import UTC, datetime, timedelta
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[2]
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

from kxbtc15m_spool import (
    append_record,
    archive_closed_segments,
    close_active_segment,
    export_compat_ticks,
    iter_records,
    spool_status,
    verify_spool,
)


def run_benchmark(n_records: int = 200) -> dict:
    if n_records < 1:
        raise ValueError("records must be >= 1")
    base = datetime(2026, 12, 30, 12, 0, 0, tzinfo=UTC)
    sample_payload = {
        "series": "KXBTC15M",
        "timestamp": base.isoformat(),
        "count": 1,
        "approved_for_execution": False,
        "counts_as_edge_evidence": False,
        "decisions": [
            {
                "contract_ticker": "KXBTC15M-26DEC301215-T65586.65",
                "recommendation": "NO TRADE",
                "reason": "benchmark",
            }
        ],
    }
    with tempfile.TemporaryDirectory(prefix="btc15-spool-bench-") as tmp:
        spool = Path(tmp).resolve() / "spool"
        t0 = time.perf_counter()
        for i in range(n_records):
            append_record(
                spool,
                sample_payload,
                recorded_at=base + timedelta(seconds=i * 20),
                min_free_bytes=0,
            )
        close_active_segment(spool)
        write_ms = (time.perf_counter() - t0) * 1000

        t1 = time.perf_counter()
        rows = list(iter_records(spool, verify_hashes=True))
        read_ms = (time.perf_counter() - t1) * 1000

        total_bytes = sum(p.stat().st_size for p in spool.rglob("*.jsonl"))
        st = spool_status(spool)
        return {
            "records": len(rows),
            "closed_segments": st["closed_segments"],
            "write_total_ms": round(write_ms, 2),
            "write_avg_ms": round(write_ms / max(1, n_records), 2),
            "read_verified_ms": round(read_ms, 2),
            "total_segment_bytes": total_bytes,
            "avg_bytes_per_record": round(total_bytes / max(1, n_records), 1),
            "est_bytes_per_day_20s": round((total_bytes / max(1, n_records)) * 4320),
            "approved_for_execution": False,
        }


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__)
    sub = ap.add_subparsers(dest="command", required=True)

    p_st = sub.add_parser("status", help="Show local spool status")
    p_st.add_argument("--spool-dir", type=Path, required=True)

    p_ar = sub.add_parser("archive", help="Hash-verified archival to external SSD root")
    p_ar.add_argument("--spool-dir", type=Path, required=True)
    p_ar.add_argument("--archive-root", type=Path, required=True)
    p_ar.add_argument("--min-archive-free-bytes", type=int, default=0)

    p_ve = sub.add_parser("verify", help="Verify SHA-256 manifests")
    p_ve.add_argument("--spool-dir", type=Path, required=True)
    p_ve.add_argument("--archive-root", type=Path, default=None)

    p_ex = sub.add_parser("export-compat", help="Export flat tick files for legacy readers")
    p_ex.add_argument("--spool-dir", type=Path, required=True)
    p_ex.add_argument("--out-dir", type=Path, required=True)
    p_ex.add_argument("--start", default=None)
    p_ex.add_argument("--end", default=None)

    p_bm = sub.add_parser("benchmark", help="Run synthetic spool write/read benchmark")
    p_bm.add_argument("--records", type=int, default=200)

    args = ap.parse_args(argv)
    if args.command == "status":
        print(json.dumps(spool_status(args.spool_dir), indent=2))
        return 0
    if args.command == "archive":
        res = archive_closed_segments(
            args.spool_dir,
            args.archive_root,
            min_archive_free_bytes=max(0, args.min_archive_free_bytes),
        )
        print(json.dumps(res, indent=2))
        return 0 if res["state"] in ("ok", "archive_unavailable") else 1
    if args.command == "verify":
        res = verify_spool(args.spool_dir, archive_root=args.archive_root)
        print(json.dumps(res, indent=2))
        return 0 if res["ok"] else 1
    if args.command == "export-compat":
        res = export_compat_ticks(args.spool_dir, args.out_dir, start=args.start, end=args.end)
        print(json.dumps(res, indent=2))
        return 0
    if args.command == "benchmark":
        print(json.dumps(run_benchmark(args.records), indent=2))
        return 0
    return 2


if __name__ == "__main__":
    raise SystemExit(main())
