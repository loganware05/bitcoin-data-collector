"""Offline, point-in-time BTC15 research features. No decision or execution hooks."""

import argparse
import json
import math
from contextlib import closing
from datetime import timedelta
from itertools import pairwise
from pathlib import Path

from kxbtc15m_index_provider import SettlementIndexQuote, counts_as_edge_evidence
from kxbtc15m_quotes import MAX_SKEW, positive, snapshot, utc
from kxbtc15m_research import Book, Journal, SPAN, STEP, slot
from kxbtc15m_settlement_model import SettlementModelConfig, estimate_p_up_settlement

YEAR = 31536000
LOOKBACK = timedelta(seconds=60)
TRAIL = timedelta(seconds=300)
MAX_INTERVAL = timedelta(seconds=45)
BASELINE = SettlementModelConfig().annualized_vol_default


def gap_points(old_mid, mid, old_p, p):
    """Signed difference of changes, in percentage points."""
    if not all(math.isfinite(x) and 0 <= x <= 1 for x in (old_mid, mid, old_p, p)):
        raise ValueError("invalid_probability")
    return round(100 * ((mid - old_mid) - (p - old_p)), 10)


def distance(index, target, move):
    if not all(math.isfinite(x) and x > 0 for x in (index, target, move)):
        raise ValueError("invalid_distance_input")
    return (index - target) / move


def realized(history, current):
    """Annualize sum of squared log returns over actual elapsed source seconds."""
    samples = sorted(
        (t, x) for t, x in history.items() if current - TRAIL <= t < current
    )
    if len(samples) < 4:
        raise ValueError("insufficient_history")
    if any(v is None for _, v in samples):
        raise ValueError("conflicting_index")
    if current - samples[-1][0] > MAX_INTERVAL or any(
        b - a > MAX_INTERVAL for (a, _), (b, _) in pairwise(samples)
    ):
        raise ValueError("sparse_history")
    elapsed = (samples[-1][0] - samples[0][0]).total_seconds()
    variance = math.fsum(
        (math.log(y) - math.log(x)) ** 2 for (_, x), (_, y) in pairwise(samples)
    )
    vol = math.sqrt(variance * YEAR / elapsed)
    if not vol:
        raise ValueError("zero_volatility")
    return vol, len(samples), elapsed


class Window:
    def __init__(self):
        self.market = None
        self.book = Book()
        self.quote = None
        self.history = {}
        self.session = 0
        self.book_error = "missing_book"

    def add(self, t, kind, data):
        if kind in (
            "discover",
            "restart",
            "disconnect",
            "sleep",
            "rollover",
            "missing",
            "expired",
            "gap",
        ):
            self.session += 1
            self.book = Book()
            self.book_error = kind if kind != "discover" else "missing_book"
            self.market = data if kind == "discover" else None
            self.quote = None
            self.history.clear()
            return
        if not self.market or data.get("ticker") != self.market["ticker"]:
            return
        if kind in ("snapshot", "delta"):
            try:
                self.book.apply(kind, data, t)
            except (KeyError, ValueError, TypeError, OverflowError):
                self.book = Book()
                self.book_error = "invalid_book"
                self.session += 1
        if kind == "index":
            self.quote = None
            try:
                quote = SettlementIndexQuote(**data["quote"])
            except (TypeError, KeyError):
                return
            if counts_as_edge_evidence(quote, now=t) and utc(quote.observed) >= slot(t):
                observed = utc(quote.observed)
                value = float(quote.value)
                self.history[observed] = (
                    value if self.history.get(observed, value) == value else None
                )
                self.quote = quote

    def endpoint(self, at):
        out = dict(at=at.isoformat(), session=self.session)
        m = self.market
        if not m:
            return dict(
                out, error="no_active_contract", index_error="no_active_contract"
            )
        try:
            target = float(positive(m["target_usd"]))
            if (
                not m["ticker"].startswith("KXBTC15M-")
                or utc(m["open_time"]) != slot(at)
                or utc(m["close_time"]) != slot(at) + STEP
            ):
                raise ValueError("invalid_contract")
        except (AttributeError, ValueError, KeyError, TypeError, OverflowError):
            return dict(
                out, error="no_active_contract", index_error="no_active_contract"
            )
        left = (utc(m["close_time"]) - at).total_seconds()
        out.update(m, seconds_left=left, final_minute=left <= 60)
        out.setdefault("comparator", None)
        q = self.quote
        if (
            not counts_as_edge_evidence(q, now=at)
            or self.history.get(utc(q.observed)) is None
        ):
            return dict(
                out,
                error="missing_or_stale_index",
                index_error="missing_or_stale_index",
            )
        observed, received = utc(q.observed), utc(q.received)
        try:
            index = float(positive(q.value))
        except ValueError:
            return dict(out, error="invalid_index", index_error="invalid_index")
        p, _ = estimate_p_up_settlement(
            settlement_index=index, target_price=target, time_remaining_seconds=left
        )
        out.update(
            index_usd=index,
            index_source=observed.isoformat(),
            index_received=received.isoformat(),
            index_age_s=(at - observed).total_seconds(),
            model_lag_s=(received - observed).total_seconds(),
            probability=p,
        )
        book = self.book
        if not book.received:
            return dict(out, error=self.book_error)
        skew = (book.received - received).total_seconds()
        out.update(
            book_received=book.received.isoformat(),
            skew_s=skew,
            book_age_s=(at - book.source).total_seconds() if book.source else None,
        )
        levels = {
            side + "_dollars": [[price, size] for price, size in bids.items()]
            for side, bids in book.levels.items()
        }
        try:
            prices = snapshot(
                dict(**m, quote_time=book.source, orderbook_fp=levels),
                m["ticker"],
                book.received,
                at,
            )
        except ValueError as exc:
            return dict(out, error=str(exc))
        out.update(
            midpoint=(prices["yes_bid"] + prices["yes_ask"]) / 2,
            spread=prices["spread"],
            book_source=prices["observed"],
        )
        if abs(skew) > MAX_SKEW.total_seconds():
            out["error"] = "receipt_skew"
        return out


def feature(at, units, reason=None, **fields):
    return (
        dict(
            at=at.isoformat(),
            units=units,
            value=None,
            valid=reason is None,
            reason=reason,
        )
        | fields
    )


def divergence(old, new, at):
    result = feature(at, "percentage_points")
    reason = new.get("error") or old.get("error")
    if not reason and any(
        old[key] != new[key]
        for key in (
            "ticker",
            "open_time",
            "close_time",
            "target_usd",
            "comparator",
            "session",
        )
    ):
        reason = "contract_or_session_changed"
    if reason:
        return feature(at, "percentage_points", reason)
    for feed in ("index", "book"):
        key = feed + "_received"
        result[feed + "_lookback_s"] = (utc(new[key]) - utc(old[key])).total_seconds()
    a, b = old["midpoint"], new["midpoint"]
    p, q = old["probability"], new["probability"]
    result.update(
        value=gap_points(a, b, p, q),
        market_change_pp=round(100 * (b - a), 10),
        model_change_pp=round(100 * (q - p), 10),
    )
    return result


def normalized(endpoint, history, at, trailing):
    units = "expected_moves"
    if endpoint.get("index_error"):
        return feature(at, units, endpoint["index_error"])
    index = endpoint["index_usd"]
    details = {}
    try:
        vol = BASELINE
        if trailing:
            vol, n, elapsed = realized(history, utc(endpoint["index_source"]))
            details.update(samples=n, elapsed_s=elapsed)
        move = index * vol * math.sqrt(endpoint["seconds_left"] / YEAR)
        z = distance(index, float(endpoint["target_usd"]), move)
    except ValueError as exc:
        return feature(at, units, str(exc))
    return feature(
        at, units, value=z, annual_volatility=vol, expected_move_usd=move, **details
    )


def indicators(journal, at):
    at = utc(at)
    if not journal.start <= at < journal.start + SPAN:
        raise ValueError("outside_run")
    prior = at - LOOKBACK
    window = Window()
    old = None
    for t, kind, data in journal.events(at):
        if t < slot(prior):
            continue
        if old is None and t > prior:
            old = window.endpoint(prior)
        window.add(t, kind, data)
    old = old or window.endpoint(prior)
    new = window.endpoint(at)
    return dict(
        version="btc15-indicators-v1",
        run_id=journal.meta["run_id"],
        mode="observation",
        previous=old,
        current=new,
        gap60=divergence(old, new, at),
        distance_default=normalized(new, window.history, at, False),
        distance_realized=normalized(new, window.history, at, True),
    )


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("file", type=Path)
    parser.add_argument("--as-of", type=utc, required=True)
    args = parser.parse_args()
    with closing(Journal(args.file)) as journal:
        print(
            json.dumps(indicators(journal, args.as_of), sort_keys=True, allow_nan=False)
        )


if __name__ == "__main__":
    main()
