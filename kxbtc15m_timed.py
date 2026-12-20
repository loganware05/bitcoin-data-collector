"""Offline only. Score an ordered synthetic BTC15 export, never an active journal."""

import argparse
import hashlib
import json
import math
import re
from collections import Counter
from datetime import timedelta
from pathlib import Path

from kxbtc15m_research import Book, STEP, SPAN, replay, slot
from kxbtc15m_quotes import MAX_AGE, MAX_SKEW, utc, positive
from kxbtc15m_index_provider import SettlementIndexQuote, counts_as_edge_evidence

DELAYS = (250, 1000, 2000)
BREAKS = {
    "disconnect",
    "sleep",
    "restart",
    "missing",
    "discover",
    "expired",
    "gap",
    "rollover",
}
SECOND = timedelta(seconds=1)


def require(ok):
    if not ok:
        raise ValueError("invalid timed export")


def interval(k, n):
    if not n:
        return None
    p = k / n
    z = 1.95996398454
    d = 1 + z * z / n
    mid = (p + z * z / (2 * n)) / d
    half = z * math.sqrt(p * (1 - p) / n + z * z / (4 * n * n)) / d
    return [max(0, mid - half), min(1, mid + half)]


def valid_quotes(row):
    for side in ("yes", "no"):
        bid, ask = (row.get(side + "_" + key) for key in ("bid", "ask"))
        if not (
            type(bid) in (int, float)
            and type(ask) in (int, float)
            and 0 <= bid <= ask <= 1
            and ask > 0
        ):
            return False
    return True


def candidate(history, t, index, strike, close):
    if history and history[-1][0] >= t:
        return None
    history.append((t, index))
    prior = next(
        (
            v
            for stamp, v in reversed(history)
            if 30 <= (t - stamp).total_seconds() <= 55
        ),
        None,
    )
    distance = index - strike
    if (
        180 <= (close - t).total_seconds() <= 480
        and prior is not None
        and 0 < abs(distance) <= 20
        and distance * (index - prior) > 0
    ):
        return "yes" if distance > 0 else "no"
    return None


class Window:
    def __init__(self, op):
        self.op = op
        self.close = op + STEP
        self.identity = self.market = self.pending = self.signal = self.comparator = (
            None
        )
        self.book = Book()
        self.history = []
        self.filtered = []
        self.results = {}
        self.epoch = self.pairs = self.timed = self.bilateral = 0
        self.seen = False
        self.gap = False
        self.snapshot_valid = False
        self.clock_start = self.clock_until = op
        self.initial = None

    def reset(self):
        self.epoch += 1
        self.book = Book()
        self.pending = None

    def ladder(self, t, side):
        b = self.book
        if t >= self.clock_until:
            return "clock", None
        if not b.received or not self.snapshot_valid:
            return "missing_book", None
        if t - b.received > MAX_SKEW or (b.source and t - b.source > MAX_AGE):
            return "stale", None
        other = "no" if side == "yes" else "yes"
        if not b.levels[other]:
            return "missing_ask", None
        if b.depth()["status"] != "bilateral":
            return "invalid_or_one_sided", None
        return None, sorted((1 - p, q) for p, q in b.levels[other].items())

    def finish(self, until):
        if self.signal is None:
            return
        for delay in DELAYS:
            deadline = self.signal["receipt"] + timedelta(milliseconds=delay)
            if delay in self.results or deadline >= until:
                continue
            reason = self.initial
            if not reason:
                if deadline >= self.close:
                    reason = "incomplete"
                elif deadline >= self.signal["valid_until"]:
                    reason = "clock"
                elif self.epoch != self.signal["epoch"]:
                    reason = "gap"
                else:
                    reason, levels = self.ladder(deadline, self.signal["side"])
                    if not reason:
                        size = sum(q for p, q in levels if p <= self.signal["ask"])
                        reason = (
                            "success"
                            if size >= 1
                            else "insufficient_size" if size else "price_moved"
                        )
            self.results[delay] = reason

    def identify(self, ticker, strike):
        require(re.fullmatch(r"KXBTC15M-[0-9A-Z.-]{1,48}", ticker))
        key = (ticker, positive(strike))
        require(self.identity in (None, key))
        self.identity = key

    def monitor(self, t, row):
        stamp = utc(row["timestamp"])
        require(
            utc(row["open_time_utc"]) == self.op
            and utc(row["close_time_utc"]) == self.close
        )
        self.identify(row["contract_ticker"], row["target_price"])
        if not (
            row["series"] == "KXBTC15M"
            and row["approved_for_execution"] is False
            and row["counts_as_edge_evidence"] is True
            and row["settlement_index_source"] in ("cf_benchmarks", "kalshi_api")
            and self.op <= stamp <= t <= stamp + MAX_SKEW
        ):
            return
        index, strike = row["settlement_index"], row["target_price"]
        require(
            all(
                type(v) in (float, int) and math.isfinite(v) and v > 0
                for v in (index, strike)
            )
        )
        self.seen |= (
            (not self.history or stamp > self.history[-1][0])
            and 180 <= (self.close - stamp).total_seconds() <= 480
            and any(
                30 <= (stamp - prev).total_seconds() <= 55 for prev, _ in self.history
            )
        )
        side = candidate(self.history, stamp, index, strike, self.close)
        if side and not self.signal:
            self.signal = dict(
                side=side,
                stamp=stamp,
                receipt=t,
                epoch=self.epoch,
                valid_until=self.clock_until,
            )
            self.initial, levels = self.ladder(t, side)
            monitor_ask = row.get(side + "_ask")
            if not self.initial and (
                type(monitor_ask) not in (int, float) or not 0 < monitor_ask <= 1
            ):
                self.initial = "missing_ask"

            if not self.initial and (
                stamp < self.clock_start
                or not any(
                    self.clock_start <= prev
                    and 30 <= (stamp - prev).total_seconds() <= 55
                    for prev, _ in self.history
                )
            ):
                self.initial = "clock"
            if self.gap:
                self.initial = "incomplete"
            if not self.initial:
                ask, size = levels[0]
                self.signal.update(
                    ask=ask, size=size, spread=ask - max(self.book.levels[side])
                )
        if not self.comparator and valid_quotes(row):
            other = candidate(self.filtered, stamp, index, strike, self.close)
            if other:
                self.comparator = (stamp, other)

    def event(self, t, kind, data):
        self.finish(t)
        if kind == "monitor":
            return self.monitor(t, data)
        if kind == "monitor_gap":
            self.gap = True
            return
        if kind == "clock":
            until = utc(data["until"])
            require(t < until <= self.close and t >= self.clock_until)
            self.clock_start, self.clock_until = t, until
            self.epoch += 1
            self.snapshot_valid = False
            return
        if kind in BREAKS:
            self.reset()
            self.market = None
            if kind == "discover":
                require(
                    utc(data["open_time"]) == self.op
                    and utc(data["close_time"]) == self.close
                )
                self.identify(data["ticker"], data["target_usd"])
                self.market = data["ticker"]
            return
        if kind not in ("index", "snapshot", "delta"):
            require(kind in ("trade", "trade_gap"))
            return
        require(self.market and data["ticker"] == self.market)
        if kind == "index":
            q = SettlementIndexQuote(**data["quote"])
            self.pending = (
                q
                if self.book.received
                and counts_as_edge_evidence(q, now=t)
                and utc(q.observed) >= self.op
                else None
            )
        else:
            if kind == "snapshot":
                self.epoch += 1
            try:
                self.book.apply(kind, data, t)
                if kind == "snapshot":
                    self.snapshot_valid = t < self.clock_until
            except (ValueError, KeyError, TypeError):
                self.reset()
                return
        # Mirror frozen P1 solely for time strata. Reconcile against replay below.
        q = self.pending
        if (
            q
            and timedelta(0) <= self.book.received - utc(q.received) <= MAX_SKEW
            and counts_as_edge_evidence(q, now=t)
            and (not self.book.source or t - self.book.source <= MAX_AGE)
        ):
            self.pending = None
            self.pairs += 1
            self.timed += int(180 <= (self.close - t).total_seconds() <= 480)
            self.bilateral += int(self.book.depth()["status"] == "bilateral")


def summarize(windows):
    signals = [w for w in windows if w.signal]
    n = len(signals)
    delays = {}
    for delay in DELAYS:
        reasons = Counter(w.results[delay] for w in signals)
        k = reasons["success"]
        delays[str(delay)] = dict(
            outcomes=dict(reasons),
            unknown=sum(
                reasons[r]
                for r in ("clock", "gap", "stale", "incomplete", "missing_book")
            ),
            fraction=k / n if n else None,
            wilson95=interval(k, n),
        )
    return dict(
        scheduled=len(windows),
        covered=sum(bool(w.pairs) for w in windows),
        missing=sum(not w.pairs for w in windows),
        pairs=sum(w.pairs for w in windows),
        timed_pairs=sum(w.timed for w in windows),
        bilateral=sum(w.bilateral for w in windows),
        evaluable=sum(w.seen and not w.gap for w in windows),
        missing_monitor=sum(not w.seen or w.gap for w in windows),
        no_signal=sum(w.seen and not w.gap and not w.signal for w in windows),
        signals=n,
        signals_with_monitor_gaps=sum(w.gap for w in signals),
        initial_means={
            key: (
                sum(values) / len(values)
                if (
                    values := [float(w.signal[key]) for w in signals if key in w.signal]
                )
                else None
            )
            for key in ("ask", "size", "spread")
        },
        sides=dict(Counter(w.signal["side"] for w in signals)),
        comparator=dict(Counter(w.comparator[1] for w in windows if w.comparator)),
        matched=sum(
            w.comparator == (w.signal["stamp"], w.signal["side"]) for w in signals
        ),
        delays_ms=delays,
    )


class Export:
    meta = {"live": False}

    def __init__(self, stream):
        self.stream = stream
        header = json.loads(next(stream))
        require(header["schema"] == "btc15-timed-synthetic-v1")
        self.start = utc(header["start"])
        require(slot(self.start) == self.start)
        self.windows = [Window(self.start + i * STEP) for i in range(192)]

    def events(self, cutoff):
        last = self.start
        ended = False
        for line in self.stream:
            stamp, kind, data = json.loads(line)
            t = utc(stamp)
            require(not ended and last <= t <= cutoff and isinstance(data, dict))
            last = t
            if kind == "end":
                require(t == cutoff)
                ended = True
            else:
                require(t < cutoff)
                self.windows[(t - self.start) // STEP].event(t, kind, data)
                if kind in ("monitor", "monitor_gap", "clock"):
                    continue
            yield t, kind, data
        require(ended)
        for w in self.windows:
            w.finish(w.close)


def score(path):
    with path.open("rb") as stream:
        digest = hashlib.file_digest(stream, "sha256").hexdigest()
        stream.seek(0)
        export = Export(stream)
        frozen = replay(export, export.start + SPAN)
        stream.seek(0)
        require(hashlib.file_digest(stream, "sha256").hexdigest() == digest)
    windows = export.windows
    total = summarize(windows)
    require(
        total["pairs"] == frozen["timely_pairs"]
        and total["bilateral"] == frozen["bilateral"]
        and total["covered"] == frozen["covered"]
    )
    return dict(
        synthetic=True,
        sha256=digest,
        p1_passes=frozen["passes"],
        p1_thresholds_met=total["covered"] >= 183
        and total["pairs"] > 0
        and 100 * total["bilateral"] >= 95 * total["pairs"],
        total=total,
        days=[summarize(windows[:96]), summarize(windows[96:])],
        primary_ms=1000,
        caution="Displayed depth only. Serial dependence limits Wilson interval interpretation.",
    )


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("export", type=Path)
    print(
        json.dumps(score(parser.parse_args().export), sort_keys=True, allow_nan=False)
    )
