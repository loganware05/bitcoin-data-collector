"""Versioned paper book observations; prices in dollars, sizes in contracts."""

import json
import math
import os
import tempfile
from datetime import UTC, datetime
from pathlib import Path
from time import monotonic


def atomic_json(path, value):
    path.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.NamedTemporaryFile(dir=path.parent, delete=False) as stream:
        temp = Path(stream.name)
        try:
            stream.write(json.dumps(value, allow_nan=False).encode())
            stream.flush()
            os.fsync(stream.fileno())
            stream.close()
            os.replace(temp, path)
        finally:
            temp.unlink(missing_ok=True)


def fill_price(levels, size=5):
    remaining, cost = size, 0.0
    for price, available in levels:
        taken = min(remaining, available)
        cost += taken * price
        remaining -= taken
        if remaining <= 1e-9:
            return round(cost / size, 6)
    return None


def normalize(raw):
    if not isinstance(raw, dict):
        raise ValueError("missing book")
    fixed = "orderbook_fp" in raw
    book = raw["orderbook_fp"] if fixed else raw.get("orderbook", raw)
    ladders = {}
    for side in ("yes", "no"):
        levels = []
        for price, quantity in book[side + "_dollars" if fixed else side] or []:
            price = float(price) / (1 if fixed else 100)
            quantity = float(quantity)
            if not 0 < price < 1 or not math.isfinite(quantity) or quantity <= 0:
                raise ValueError("invalid level")
            levels.append([price, quantity])
        ladders[side + "_bids"] = sorted(levels, reverse=True)
    for side, other in [("yes", "no"), ("no", "yes")]:
        ladders[side + "_asks"] = [
            [round(1 - p, 6), q] for p, q in ladders[other + "_bids"]
        ]
    yes, no = ladders["yes_bids"], ladders["no_bids"]
    if not yes or not no:
        raise ValueError("one-sided book")
    if yes[0][0] + no[0][0] > 1.0000001:
        raise ValueError("crossed book")
    return ladders


def capture(client, report, index_received, index_ms):
    start = monotonic()
    raw = client.fetch_market_orderbook(report["contract_ticker"])
    received = datetime.now(UTC)
    row = {
        k: report.get(k)
        for k in (
            "contract_ticker",
            "timestamp",
            "open_time_utc",
            "close_time_utc",
            "settlement_index",
            "settlement_index_source",
        )
    }
    row.update(
        book_received=received.isoformat(),
        book_ms=round((monotonic() - start) * 1000, 2),
        index_received=index_received.isoformat() if index_received else None,
        index_ms=index_ms,
        index_source_time=(
            getattr(client, "cf_brti_source_time", None)
            if row["settlement_index_source"] == "cf_benchmarks"
            else None
        ),
        skew_s=(received - index_received).total_seconds() if index_received else None,
        raw_book=raw,
        book_source_time=raw.get("timestamp") if isinstance(raw, dict) else None,
        sequence=raw.get("seq") if isinstance(raw, dict) else None,
    )
    try:
        levels = normalize(raw)
        row.update(
            levels=levels,
            five_contract_vwap={k: fill_price(v) for k, v in levels.items()},
        )
    except (ValueError, TypeError, KeyError, AttributeError) as exc:
        row["invalid_book"] = str(exc)
    return row
