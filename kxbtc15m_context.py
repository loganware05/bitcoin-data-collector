"""Optional BTC15 context from a stopped journal and point-in-time evidence."""

import argparse
import json
import math
from collections import defaultdict
from contextlib import closing
from datetime import timedelta
from decimal import Decimal
from pathlib import Path

from kxbtc15m_indicators import Window, feature, indicators
from kxbtc15m_quotes import positive, snapshot, utc
from kxbtc15m_research import Journal, slot

MINUTE = timedelta(seconds=60)
UNITS = {
    "closing": "USD",
    "flow": "signed_fraction",
    "liquidity": "USD_per_contract",
    "vwap": "USD",
}
ZERO = Decimal(0)


def require(ok, reason):
    if not ok:
        raise ValueError(reason)


def records(rows, kind, at):
    for row in rows:
        if row["kind"] == kind and utc(row["received"]) <= at:
            yield row


def proof(rows, kind, at):
    matches = [
        r for r in records(rows, kind, at) if kind == "rules" or utc(r["through"]) == at
    ]
    require(
        len(matches) == 1
        and matches[0].get("verified") is True
        and matches[0].get("reference"),
        "missing_or_ambiguous_" + kind,
    )
    return matches[0]


def closing_average(at, market, rows):
    rule = proof(rows, "rules", at)
    start = utc(market["close_time"]) - MINUTE
    target = positive(market["target_usd"])
    require(
        rule["index"] == "BRTI"
        and rule["weights"] == "equal"
        and rule["rounding"] == "none"
        and rule["comparator"] == market["comparator"]
        and rule["comparator"] in ("greater", "greater_or_equal")
        and positive(rule["target_usd"]) == target
        and utc(rule["close_time"]) == utc(market["close_time"]),
        "unsupported_rules",
    )
    grid = [utc(t) for t in rule["grid"]]
    require(
        grid
        and grid == sorted(set(grid))
        and start <= grid[0]
        and grid[-1] < start + MINUTE,
        "invalid_grid",
    )
    require(at >= start, "before_final_minute")
    due = {t for t in grid if t <= at}
    samples = {}
    for row in records(rows, "brti", at):
        t = utc(row["source"])
        require(
            row["original"] is True
            and row["verified"] is True
            and t in due
            and t <= utc(row["received"])
            and t not in samples,
            "invalid_or_revised_sample",
        )
        samples[t] = positive(row["value"])
    k, n = len(samples), len(grid)
    info = dict(
        observed=k,
        scheduled=n,
        due=len(due),
        fraction=k / n,
        complete=k == len(due),
        comparator=rule["comparator"],
    )
    if k != len(due):
        return feature(at, "USD", "missing_samples", **info)
    if k == n:
        return feature(at, "USD", "await_settlement", **info)
    boundary = (target * n - sum(samples.values(), ZERO)) / (n - k)
    current = market.get("index_usd")
    return feature(
        at,
        "USD",
        value=float(boundary),
        index_minus_required_usd=(
            current - float(boundary) if current is not None else None
        ),
        **info
    )


def coverage(rows, kind, at, start):
    record = proof(rows, kind, at)
    require(
        utc(record["start"]) == start
        and utc(record["received"]) == at
        and type(record["count"]) is int
        and record["count"] >= 0
        and record["complete"] is True,
        "incomplete_coverage",
    )
    return record


def flow(at, events, rows):
    start = at - MINUTE
    require(start >= slot(at), "partial_contract")
    proof_row = coverage(rows, "kalshi_coverage", at, start)
    require(
        all(
            type(proof_row[k]) is int and proof_row[k] >= 0
            for k in ("sid", "first_seq")
        ),
        "invalid_cursor",
    )
    prior = []
    seen = {}
    trades = []
    for received, kind, data in events:
        if (
            kind
            in (
                "trade_gap",
                "gap",
                "sleep",
                "disconnect",
                "restart",
                "discover",
                "rollover",
                "missing",
            )
            and received > start
        ):
            raise ValueError("interrupted_flow")
        if kind != "trade":
            continue
        source = utc(data["source"])
        require(
            slot(at) <= source <= received
            and data["venue"] == "kalshi"
            and data["side"] in ("yes", "no")
            and data["trade_id"],
            "invalid_trade",
        )
        size = positive(data["size"])
        key = data["trade_id"]
        identity = (source, data["side"], size)
        if key in seen:
            require(seen[key] == identity, "conflicting_trade")
            continue
        seen[key] = identity
        if source <= start:
            if received <= start:
                prior.append(size)
            continue
        require(
            data["sid"] == proof_row["sid"]
            and type(data["seq"]) is int
            and data["seq"] == proof_row["first_seq"] + len(trades),
            "trade_gap",
        )
        trades.append((data["side"], size))
    require(len(trades) == proof_row["count"], "trade_count_mismatch")
    require(trades, "zero_volume")
    yes = sum((q for side, q in trades if side == "yes"), ZERO)
    no = sum((q for side, q in trades if side == "no"), ZERO)
    threshold = sorted(prior)[math.ceil(0.95 * len(prior)) - 1] if prior else None
    return feature(
        at,
        UNITS["flow"],
        value=float((yes - no) / (yes + no)),
        yes_contracts=float(yes),
        no_contracts=float(no),
        prior_prints=len(prior),
        prior_p95_contracts=float(threshold) if threshold else None,
        large_prints=sum(q >= threshold for _, q in trades) if threshold else None,
    )


def anchored(at, market, rows):
    start = utc(market["open_time"])
    cert = coverage(rows, "coinbase_coverage", at, start)
    require(
        type(cert["first_id"]) is int
        and cert["first_id"] >= 0
        and cert["product"] == "BTC-USD",
        "wrong_anchor",
    )
    prices = {}
    for row in records(rows, "coinbase", at):
        t = utc(row["source"])
        require(
            start <= t <= utc(row["received"])
            and row["product"] == "BTC-USD"
            and row["maker"] in ("buy", "sell"),
            "invalid_spot_trade",
        )
        key = row["trade_id"]
        require(type(key) is int, "bad_trade_id")
        item = (
            t,
            positive(row["price"]),
            positive(row["btc"]),
            row["maker"],
            utc(row["received"]),
        )
        if key in prices:
            require(item[:4] == prices[key][:4], "conflicting_trade")
            item = min(item, prices[key])
        prices[key] = item
    require(len(prices) == cert["count"], "spot_count_mismatch")
    require(prices, "zero_volume")
    target = positive(market["target_usd"])
    cost = volume = buy = cross_volume = ZERO
    last = old = previous = None
    crossings = 0
    for i, key in enumerate(sorted(prices)):
        require(key == cert["first_id"] + i, "spot_gap")
        t, price, qty, maker, received = prices[key]
        require(previous is None or t >= previous, "out_of_order_trade")
        require(not (t <= at - MINUTE < received), "late_spot_trade")
        cost += price * qty
        volume += qty
        if maker == "sell":
            buy += qty
        if last is not None and (last < target <= price or last > target >= price):
            crossings += 1
            cross_volume += qty
        if t <= at - MINUTE:
            old = cost / volume
        previous, last = t, price
    avg = cost / volume
    return feature(
        at,
        "USD",
        value=float(avg),
        volume_btc=float(volume),
        aggressive_buy_btc=float(buy),
        aggressive_sell_btc=float(volume - buy),
        spot_minus_vwap_usd=float(last - avg),
        vwap_minus_target_usd=float(avg - target),
        slope_usd_per_minute=float(avg - old) if old else None,
        target_crossings=crossings,
        crossing_print_btc=float(cross_volume),
        last_trade_age_s=(at - previous).total_seconds(),
    )


def liquidity(at, events, market):
    window = Window()
    depleted = defaultdict(Decimal)
    restored = {"yes": ZERO, "no": ZERO}
    baseline = None
    for received, kind, data in events:
        if kind in ("delta", "snapshot") and data.get("ticker") != market["ticker"]:
            continue
        before = window.session
        window.add(received, kind, data)
        if window.session != before or kind == "snapshot":
            depleted.clear()
            restored = {"yes": ZERO, "no": ZERO}
            baseline = received if kind == "snapshot" and window.book.received else None
        elif kind == "delta" and received > at - MINUTE and window.book.received:
            key = (data["side"], Decimal(str(data["price"])))
            change = Decimal(str(data["change"]))
            if change < 0:
                depleted[key] -= change
            else:
                refill = min(depleted[key], change)
                restored[key[0]] += refill
                depleted[key] -= refill
    book = window.book
    require(book.received and book.source, "missing_book_time")
    levels = {
        s + "_dollars": [[p, q] for p, q in bids.items()]
        for s, bids in book.levels.items()
    }
    quote = snapshot(
        dict(**market, quote_time=book.source, orderbook_fp=levels),
        market["ticker"],
        book.received,
        at,
    )
    depth = book.depth()
    require(depth["status"] == "bilateral", "invalid_depth")
    sides = {}
    for side, other in (("yes", "no"), ("no", "yes")):
        vwap = depth[side + "_asks"]
        sides[side] = dict(
            bid=quote[side + "_bid"],
            ask=quote[side + "_ask"],
            bid_contracts=float(quote[side + "_bid_size"]),
            ask_contracts=float(quote[other + "_bid_size"]),
            five_ask=vwap,
            thin=vwap is None,
            ask_restored_contracts=(
                float(restored[other]) if baseline and baseline <= at - MINUTE else None
            ),
        )
    y, n = sides["yes"]["bid_contracts"], sides["no"]["bid_contracts"]
    return feature(
        at,
        UNITS["liquidity"],
        top_bid_imbalance=(y - n) / (y + n),
        value=quote["spread"],
        source=quote["observed"],
        received=quote["received"],
        **sides
    )


def context(journal, at, evidence=None, disabled=()):
    at = utc(at)
    report = indicators(journal, at)
    market = report["current"]
    ticker = market.get("ticker")
    events = [
        (t, k, d)
        for t, k, d in journal.events(at)
        if t >= slot(at) and (k != "trade" or d.get("ticker") == ticker)
    ]
    rows = []
    if evidence is not None:
        require(
            evidence["version"] == 1 and evidence["run_id"] == journal.meta["run_id"],
            "wrong_evidence",
        )
        rows = [r for r in evidence["records"] if r["ticker"] == ticker]
    results = {}
    for key, compute in {
        "closing": lambda: closing_average(at, market, rows),
        "flow": lambda: flow(at, events, rows),
        "liquidity": lambda: liquidity(at, events, market),
        "vwap": lambda: anchored(at, market, rows),
    }.items():
        try:
            require(key not in disabled, "disabled")
            require(ticker, "no_active_contract")
            results[key] = compute()
        except ValueError as exc:
            results[key] = feature(at, UNITS[key], str(exc))
        except (KeyError, TypeError, OverflowError, ArithmeticError):
            results[key] = feature(at, UNITS[key], "invalid_evidence")
    report["context_v1"] = results
    return report


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("file", type=Path)
    parser.add_argument("--as-of", type=utc, required=True)
    parser.add_argument("--evidence", type=Path)
    parser.add_argument("--disable", action="append", choices=UNITS, default=[])
    args = parser.parse_args()
    evidence = json.loads(args.evidence.read_text()) if args.evidence else None
    with closing(Journal(args.file)) as journal:
        print(
            json.dumps(
                context(journal, args.as_of, evidence, args.disable),
                sort_keys=True,
                allow_nan=False,
            )
        )


if __name__ == "__main__":
    main()
