"""Read-only reconciliation of a fixed 48-hour paper cohort."""

import argparse
import hashlib
import json
from datetime import UTC, datetime, timedelta
from pathlib import Path

import numpy as np

STEP = timedelta(minutes=15)


def health(roots, start):
    end = start + 192 * STEP
    low, high = [t.strftime("kxbtc15m_tick_%Y%m%dT%H%M%SZ.json") for t in (start, end)]
    files = {}
    for root in roots:
        for p in (root / "depth_v1").glob("kxbtc15m_tick_*.json"):
            if low <= p.name <= high:
                files.setdefault(p.name, []).append(p)
    windows = set()
    times, skews, excluded = [], [], []
    last_book = last_index = None
    paired = bilateral = 0
    for name, paths in sorted(files.items()):
        try:
            data = paths[0].read_bytes()
            if any(
                hashlib.sha256(p.read_bytes()).digest() != hashlib.sha256(data).digest()
                for p in paths[1:]
            ):
                raise ValueError("conflicting copies")
            samples = json.loads(data)["samples"]
            accepted = []
            for row in samples:
                op, cl, t = [
                    datetime.fromisoformat(row[k])
                    for k in ("open_time_utc", "close_time_utc", "book_received")
                ]
                if (
                    not start <= op <= t < cl <= end
                    or cl - op != STEP
                    or (op - start) % STEP != timedelta(0)
                ):
                    continue
                index = row.get("index_received")
                verified = (
                    row["settlement_index_source"] in {"cf_benchmarks", "kalshi_api"}
                    and row["settlement_index"] is not None
                    and index
                )
                book = bool(row.get("raw_book"))
                skew = row.get("skew_s")
                fresh = True
                for source_time in (
                    row.get("book_source_time"),
                    row.get("index_source_time"),
                ):
                    if source_time is None:
                        continue
                    src = (
                        datetime.fromisoformat(source_time)
                        if isinstance(source_time, str)
                        else datetime.fromtimestamp(
                            source_time / (1000 if source_time > 1e11 else 1), UTC
                        )
                    )
                    fresh &= -1 <= (t - src).total_seconds() <= 30
                accepted.append(
                    (
                        op,
                        t,
                        index if verified else None,
                        book,
                        skew,
                        fresh,
                        bool(row.get("levels")),
                    )
                )
            for op, t, index, book, skew, fresh, valid in accepted:
                if book:
                    last_book = max(t.isoformat(), last_book or "")
                if index:
                    last_index = max(index, last_index or "")
                if book and index and skew is not None:
                    skews.append(skew)
                    if 0 <= skew <= 5 and fresh:
                        paired += 1
                        bilateral += int(valid)
                        windows.add(op)
                        times.append(t)
        except (OSError, ValueError, TypeError, KeyError, OverflowError) as exc:
            excluded.append([name, str(exc)])
    percentile = lambda x: np.percentile(x, [50, 95]).tolist() if x else []
    times.sort()
    gaps = [(b - a).total_seconds() for a, b in zip(times, times[1:])]
    missing = [
        (start + i * STEP).isoformat()
        for i in range(192)
        if start + i * STEP not in windows
    ]
    now = datetime.now(UTC)
    elapsed = max(0, min(192, int((now - start) // STEP)))
    completed_missing = [t for t in missing if datetime.fromisoformat(t) + STEP <= now]
    longest = run = 0
    for i in range(elapsed):
        run = 0 if start + i * STEP in windows else run + 1
        longest = max(longest, run)
    return dict(
        start=start.isoformat(),
        end=end.isoformat(),
        scheduled=192,
        observed=len(windows),
        elapsed_windows=elapsed,
        missing_completed=completed_missing,
        longest_missing_windows=longest,
        last_book=last_book,
        last_verified_index=last_index,
        paired=paired,
        bilateral=bilateral,
        gaps_p50_p95_s=percentile(gaps),
        skew_p50_p95_s=percentile(skews),
        quarantined=excluded,
        passed=now >= end
        and len(windows) >= 183
        and paired > 0
        and bilateral / paired >= 0.95,
    )


if __name__ == "__main__":
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--start", required=True, type=datetime.fromisoformat)
    ap.add_argument("roots", type=Path, nargs="+")
    args = ap.parse_args()
    if args.start.tzinfo is None:
        ap.error("Use timezone-aware UTC start")
    print(json.dumps(health(args.roots, args.start), indent=2))
