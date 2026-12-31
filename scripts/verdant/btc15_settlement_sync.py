#!/usr/bin/env python3
"""Offline CLI for Stage 2 finalized-page settlement archival and reconciliation.

Subcommands:
  ingest-archive - Load verified receipt archive and reconcile into state dir
  ingest-pages   - Ingest an offline captured pages JSON via strict adapter + archive
  status         - Display independent current status vs preserved last-good generation
  history        - Display immutable per-contract settlement history (incl. late corrections)

Read-only with respect to decision roots; never touches LaunchAgents, live labels, or orders.
"""

from __future__ import annotations

import argparse
import json
import sys
from datetime import timedelta
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[2]
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

from kxbtc15m_quotes import utc
from kxbtc15m_settlement_adapter import (
    MAX_PAGE_BYTES,
    fetch_finalized_pages,
    load_receipt_archive,
    parse_strict_json,
    write_receipt_archive,
)
from kxbtc15m_settlement_store import contract_history, read_status, sync_generation


def _capture_from_pages_file(pages_path: Path, *, max_pages: int):
    import os
    import stat

    fd = os.open(pages_path, os.O_RDONLY | os.O_NOFOLLOW)
    with os.fdopen(fd, "rb") as stream:
        st = os.fstat(fd)
        if not stat.S_ISREG(st.st_mode):
            raise FileNotFoundError("pages_file_not_regular")
        raw = stream.read(MAX_PAGE_BYTES + 1)
    captured = parse_strict_json(raw)
    last_received = {"ts": None}

    def transport(cursor: str | None, attempt: int) -> tuple[int, bytes, dict[str, str]]:
        key = cursor or "first"
        record = captured.get(key)
        if not isinstance(record, dict):
            return 404, b'{"error":"cursor_not_found"}', {}
        rec_ts = record.get("received")
        if rec_ts is None:
            return 422, b'{"error":"missing_received_timestamp"}', {}
        last_received["ts"] = utc(rec_ts)
        body = json.dumps(record, allow_nan=False, separators=(",", ":")).encode("utf-8")
        return 200, body, {}

    def now_fn():
        if last_received["ts"] is not None:
            return last_received["ts"]
        first = captured.get("first")
        if isinstance(first, dict) and first.get("received") is not None:
            return utc(first["received"])
        return utc("1970-01-01T00:00:00Z")

    return fetch_finalized_pages(transport, max_pages=max_pages, now_fn=now_fn, max_retries=1)


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__)
    sub = ap.add_subparsers(dest="command", required=True)

    p_arch = sub.add_parser("ingest-archive", help="Reconcile from a verified receipt archive")
    p_arch.add_argument("--archive-dir", type=Path, required=True)
    p_arch.add_argument("--capture-id", required=True)
    p_arch.add_argument("--state-dir", type=Path, required=True)
    p_arch.add_argument("--local", type=Path, required=True)
    p_arch.add_argument("--external", type=Path, required=True)
    p_arch.add_argument("--start", required=True)
    p_arch.add_argument("--cutoff", required=True)
    p_arch.add_argument("--producer", required=True)

    p_pages = sub.add_parser("ingest-pages", help="Archive and reconcile an offline pages JSON")
    p_pages.add_argument("--pages", type=Path, required=True)
    p_pages.add_argument("--archive-dir", type=Path, required=True)
    p_pages.add_argument("--capture-id", required=True)
    p_pages.add_argument("--state-dir", type=Path, required=True)
    p_pages.add_argument("--local", type=Path, required=True)
    p_pages.add_argument("--external", type=Path, required=True)
    p_pages.add_argument("--start", required=True)
    p_pages.add_argument("--cutoff", required=True)
    p_pages.add_argument("--producer", required=True)
    p_pages.add_argument("--max-pages", type=int, default=10)

    p_st = sub.add_parser("status", help="Show independent current sync status")
    p_st.add_argument("--state-dir", type=Path, required=True)
    p_st.add_argument("--now", default=None)
    p_st.add_argument("--max-age-seconds", type=int, default=1800)

    p_hi = sub.add_parser("history", help="Show immutable settlement history for a contract")
    p_hi.add_argument("--state-dir", type=Path, required=True)
    p_hi.add_argument("--ticker", required=True)

    args = ap.parse_args(argv)
    if args.command == "ingest-archive":
        capture = load_receipt_archive(args.archive_dir, args.capture_id)
        report = sync_generation(
            state_dir=args.state_dir,
            roots={"local": args.local, "external": args.external},
            capture=capture,
            start=args.start,
            cutoff=args.cutoff,
            producer=args.producer,
        )
        print(json.dumps(report, indent=2))
        return 0
    if args.command == "ingest-pages":
        capture = _capture_from_pages_file(args.pages, max_pages=args.max_pages)
        write_receipt_archive(args.archive_dir, capture, capture_id=args.capture_id)
        report = sync_generation(
            state_dir=args.state_dir,
            roots={"local": args.local, "external": args.external},
            capture=capture,
            start=args.start,
            cutoff=args.cutoff,
            producer=args.producer,
        )
        print(json.dumps(report, indent=2))
        return 0
    if args.command == "status":
        status = read_status(
            args.state_dir,
            args.now,
            max_age=timedelta(seconds=max(0, args.max_age_seconds)),
        )
        print(json.dumps(status, indent=2))
        return 0
    if args.command == "history":
        rows = contract_history(args.state_dir, args.ticker)
        print(json.dumps({"ticker": args.ticker, "revisions": rows}, indent=2))
        return 0
    return 2


if __name__ == "__main__":
    raise SystemExit(main())
