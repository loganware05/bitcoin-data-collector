"""Isolated full-size historical simulations. No broker or ledger access."""

from collections import Counter
from decimal import Decimal, ROUND_CEILING

from kxbtc15m_quotes import positive

SIZE = 5
CENT = Decimal("0.01")
SCENARIOS = {"base": (1, 0), "delayed": (3, 0), "adverse": (1, 1), "legacy_2c": (1, 0)}


def multiplier(terms, ticker):
    """Never infer a series rate or treat a missing event check as no override."""
    if (
        terms.get("series") != "KXBTC15M"
        or terms.get("verified") is not True
        or terms.get("type") != "quadratic"
        or terms.get("rounding") != "centicent"
        or not terms.get("reference")
        or ticker not in terms.get("events", {})
    ):
        return None
    override = terms["events"][ticker]
    return positive(terms["multiplier"] if override is None else override)


def fee(price, rate):
    if rate is None:
        return SIZE * Decimal(".02")
    cost = price * SIZE
    raw = rate * Decimal(".07") * cost * (1 - price)
    return (cost + raw).quantize(Decimal(".0001"), rounding=ROUND_CEILING) - cost


def simulate(row, p, scenario, rate):
    latency, slip = SCENARIOS[scenario]
    if scenario != "legacy_2c" and rate is None:
        return dict(status="unverified_fee")
    if scenario == "legacy_2c":
        rate = None
    chance = Decimal(str(p))
    edges = {}
    for side, prob in (("yes", chance), ("no", 1 - chance)):
        ask = Decimal(str(row["signal"][side + "_ask"]))
        edges[side] = prob - ask - fee(ask, rate) / SIZE
    side = max(edges, key=edges.get)
    if edges[side] <= 0:
        return dict(status="NO TRADE")
    result = dict(
        side=side, status="missed", expected_net_each=float(edges[side]), quantity=0
    )
    book = row["books"].get(str(latency))
    if not book:
        return dict(result, reason="missing_entry")
    other = "no" if side == "yes" else "yes"
    price = Decimal(str(book[side + "_ask"])) + slip * CENT
    if price >= 1 or Decimal(book[other + "_bid_size"]) < SIZE:
        return dict(result, reason="price_or_size", entry_at=book["received"])
    entry_fee = fee(price, rate)
    cost = price * SIZE + entry_fee
    result.update(
        status="filled",
        quantity=SIZE,
        entry=float(price),
        entry_at=book["received"],
        entry_fee=float(entry_fee),
        settlement=None,
        early_exit=None,
        worst=float(-cost),
        best=float(SIZE - cost),
    )
    if row["y"] is not None:
        won = row["y"] == int(side == "yes")
        result["settlement"] = float((SIZE if won else 0) - cost)
    later = row["books"].get("60")
    if later and Decimal(later[side + "_bid_size"]) >= SIZE:
        bid = Decimal(str(later[side + "_bid"])) - slip * CENT
        if bid > 0:
            charge = fee(bid, rate)
            result.update(
                exit_at=later["received"],
                bid=float(bid),
                exit_fee=float(charge),
                early_exit=float(SIZE * bid - charge - cost),
            )
    return result


def summary(attempts, scheduled):
    counts = Counter(a["status"] for a in attempts)
    fills = [a for a in attempts if a["status"] == "filled"]
    n = counts["missed"] + len(fills)
    result = dict(
        scheduled=scheduled,
        decisions=dict(counts),
        attempts=n,
        fills=len(fills),
        quantity=len(fills) * SIZE,
        misses=counts["missed"],
        fill_rate=len(fills) / n if n else None,
        missing=scheduled - len(attempts),
    )
    for basis in ("settlement", "early_exit"):
        closed = [a[basis] for a in fills if a[basis] is not None]
        pending = [a for a in fills if a[basis] is None]
        balance = peak = drawdown = 0.0
        for net in closed:
            balance += net
            peak = max(peak, balance)
            drawdown = max(drawdown, peak - balance)
        result[basis] = dict(
            closed=len(closed),
            unresolved=len(pending),
            coverage=len(closed) / scheduled,
            closed_net=balance if closed else None,
            realized_per_scheduled=balance / scheduled if closed else None,
            drawdown=drawdown if closed else None,
            worst_loss=min(0, min(closed)) if closed else None,
            settlement_bounds=(
                [balance + sum(a[k] for a in pending) for k in ("worst", "best")]
                if fills and basis == "settlement"
                else None
            ),
        )
    return result
