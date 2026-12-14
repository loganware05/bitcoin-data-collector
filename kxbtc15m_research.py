"""BTC15 v1 research journal and causal replay. All times are UTC."""

import hashlib
import json
import os
import sqlite3
from collections import Counter
from datetime import UTC, datetime, timedelta
from decimal import Decimal
from pathlib import Path
from uuid import uuid4

from kxbtc15m_depth import fill_price, normalize
from kxbtc15m_index_provider import SettlementIndexQuote, counts_as_edge_evidence
from kxbtc15m_quotes import MAX_AGE, MAX_SKEW, positive, utc

STEP = timedelta(minutes=15)
CONFIG = dict(
    schema=1,
    series="KXBTC15M",
    windows=192,
    cadence_s=15,
    size=5,
    max_skew_s=MAX_SKEW.total_seconds(),
    max_age_s=MAX_AGE.total_seconds(),
)
SPAN = STEP * CONFIG["windows"]
SIDES = ("yes", "no")


def slot(t):
    return t.replace(minute=t.minute // 15 * 15, second=0, microsecond=0)


def contract(raw, now):
    op, close = utc(raw["open_time"]), utc(raw["close_time"])
    ticker = raw["ticker"]
    if (
        not ticker.startswith("KXBTC15M-")
        or raw.get("series_ticker", "KXBTC15M") != "KXBTC15M"
        or raw.get("status") not in ("active", "open")
        or op != slot(now)
        or close != op + STEP
    ):
        raise ValueError("inactive")
    return dict(
        ticker=ticker,
        open_time=op.isoformat(),
        close_time=close.isoformat(),
        target_usd=str(positive(raw["floor_strike"])),
        comparator=raw.get("strike_type"),
    )


def metadata(start, sha, live):
    start = utc(start)
    if start != slot(start):
        raise ValueError("align start to a UTC quarter-hour")
    return dict(
        **CONFIG,
        run_id=uuid4().hex,
        start=start.isoformat(),
        sha=sha,
        live=live,
        config_hash=hashlib.sha256(
            json.dumps(CONFIG, sort_keys=True).encode()
        ).hexdigest()
    )


class Journal:
    """One writer. SQLite commits each observation and enforces persistent print identity."""

    def __init__(self, path, start=None, sha=None, live=False):
        path = Path(path).resolve()
        if start is None:
            self.db = sqlite3.connect(path.as_uri() + "?mode=ro", uri=True)
        else:
            meta = metadata(start, sha, live)
            try:
                os.close(os.open(path, os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o600))
            except FileExistsError:
                if path.stat().st_mode & 0o077:
                    raise ValueError("private file required")
            else:
                with sqlite3.connect(path) as db:
                    db.execute("CREATE TABLE run(meta TEXT)")
                    db.execute("INSERT INTO run VALUES (?)", (json.dumps(meta),))
                    db.execute(
                        "CREATE TABLE events(receipt TEXT, kind TEXT, payload TEXT, print_id TEXT UNIQUE)"
                    )
                db.close()
            self.db = sqlite3.connect(path)
            self.db.execute("PRAGMA locking_mode=EXCLUSIVE")
            self.db.execute("BEGIN EXCLUSIVE")
        self.meta = json.loads(self.db.execute("SELECT meta FROM run").fetchone()[0])
        self.start = utc(self.meta["start"])
        if any(self.meta.get(k) != v for k, v in CONFIG.items()) or (
            start is not None
            and any(meta[k] != self.meta[k] for k in meta if k != "run_id")
        ):
            self.db.close()
            raise ValueError("incompatible run")
        row = self.db.execute(
            "SELECT receipt FROM events ORDER BY rowid DESC LIMIT 1"
        ).fetchone()
        self.last = utc(row[0]) if row else self.start

    def close(self):
        self.db.close()

    def append(self, when, kind, **data):
        when = utc(when)
        if when < self.last:
            raise ValueError("clock regression")
        key = "kalshi:" + data["trade_id"] if kind == "trade" else None
        with self.db:
            self.db.execute(
                "INSERT INTO events VALUES (?,?,?,?) ON CONFLICT(print_id) DO NOTHING",
                (when.isoformat(), kind, json.dumps(data, allow_nan=False), key),
            )
        self.last = when

    def events(self, cutoff):
        for stamp, kind, payload in self.db.execute(
            "SELECT receipt,kind,payload FROM events WHERE receipt<=? ORDER BY rowid",
            (utc(cutoff).isoformat(),),
        ):
            yield utc(stamp), kind, json.loads(payload)


class Book:
    def __init__(self):
        self.levels = {s: {} for s in SIDES}
        self.sid = self.seq = self.received = self.source = None

    def apply(self, kind, data, when):
        sid, seq = data["sid"], data["seq"]
        if type(sid) != int or type(seq) != int or min(sid, seq) < 0:
            raise ValueError("sequence")
        source = utc(data["source"]) if data["source"] else None
        if source and not slot(when) <= source <= when <= source + MAX_AGE:
            raise ValueError("late or future book")
        if kind == "snapshot":
            self.__init__()
            for side in SIDES:
                for price, qty in data[side]:
                    p = positive(price)
                    if p >= 1 or p in self.levels[side]:
                        raise ValueError("price")
                    self.levels[side][p] = positive(qty)
        else:
            if sid != self.sid or seq != self.seq + 1:
                raise ValueError("gap")
            side = data["side"]
            p = positive(data["price"])
            change = str(data["change"])
            delta = positive(change.removeprefix("-")) * (
                -1 if change.startswith("-") else 1
            )
            qty = self.levels[side].get(p, Decimal(0)) + delta
            if p >= 1 or qty < 0:
                raise ValueError("bad delta")
            if qty:
                self.levels[side][p] = qty
            else:
                del self.levels[side][p]
        self.sid, self.seq, self.received, self.source = sid, seq, when, source

    def depth(self):
        try:
            ladders = normalize(
                {
                    "orderbook_fp": {
                        s + "_dollars": list(self.levels[s].items()) for s in SIDES
                    }
                }
            )
        except ValueError as exc:
            return {"status": str(exc)}
        return dict(
            status="bilateral",
            **{s: fill_price(levels, 5) for s, levels in ladders.items()}
        )


def replay(journal, cutoff):
    cutoff = utc(cutoff)
    start = journal.start
    end = start + SPAN
    counts = Counter()
    covered = set()
    book = Book()
    market = None
    finished = False
    last_pair = pending = None
    skews = []
    for t, kind, data in journal.events(cutoff):
        if t >= end:
            finished |= kind == "end"
            continue
        counts[kind] += 1
        if pending and (
            kind
            in (
                "restart",
                "disconnect",
                "discover",
                "gap",
                "sleep",
                "index",
                "rollover",
                "missing",
            )
            or t - utc(pending.received) > MAX_SKEW
        ):
            counts["unknown"] += 1
            pending = None
        if kind in (
            "rollover",
            "restart",
            "disconnect",
            "discover",
            "expired",
            "missing",
            "gap",
            "sleep",
        ):
            book = Book()
            market = data if kind == "discover" else None
            continue
        if (
            not market
            or t >= utc(market["close_time"])
            or data.get("ticker") != market["ticker"]
        ):
            continue
        if kind in ("snapshot", "delta"):
            try:
                book.apply(kind, data, t)
            except (ValueError, KeyError, TypeError):
                book = Book()
                counts["invalid_book"] += 1
                if pending:
                    counts["unknown"] += 1
                    pending = None
        if kind == "index":
            quote = SettlementIndexQuote(**data["quote"])
            if not counts_as_edge_evidence(quote, now=t) or utc(quote.observed) < slot(
                t
            ):
                counts["unverified"] += 1
                continue
            if not book.received:
                counts["unknown"] += 1
                continue
            pending = quote
        if (
            kind not in ("index", "snapshot", "delta")
            or not pending
            or not book.received
        ):
            continue
        # Original P1 requires the book receipt at or after the index receipt.
        skew = (book.received - utc(pending.received)).total_seconds()
        if not 0 <= skew <= MAX_SKEW.total_seconds() or not counts_as_edge_evidence(
            pending, now=t
        ):
            continue
        if book.source and t - book.source > MAX_AGE:
            continue
        pending = None
        skews.append(skew)
        covered.add(slot(t))
        counts["pairs"] += 1
        depth = book.depth()
        counts[depth["status"]] += 1
        last_pair = dict(
            at=t.isoformat(), ticker=market["ticker"], skew_s=skew, depth=depth
        )
    if pending:
        counts["unknown"] += 1
    skews.sort()
    missing = [
        (start + i * STEP).isoformat()
        for i in range(192)
        if start + i * STEP not in covered and start + (i + 1) * STEP <= cutoff
    ]
    valid, pairs = counts["bilateral"], counts["pairs"]
    eligible = finished and journal.meta["live"] and cutoff >= end
    current = market if market and cutoff < utc(market["close_time"]) else None
    fresh = (
        current
        and book.received
        and cutoff - book.received <= MAX_SKEW
        and (not book.source or cutoff - book.source <= MAX_AGE)
    )
    return dict(
        run=journal.meta,
        as_of=cutoff.isoformat(),
        events=dict(counts),
        covered=len(covered),
        scheduled=192,
        missing=missing,
        timely_pairs=pairs,
        skew_p50_s=skews[len(skews) // 2] if skews else None,
        skew_p95_s=skews[int((len(skews) - 1) * 0.95)] if skews else None,
        bilateral=valid,
        bilateral_fraction=valid / pairs if pairs else None,
        last_pair=last_pair,
        current_market=current,
        current_depth=book.depth() if fresh else None,
        passes=(
            (len(covered) >= 183 and pairs > 0 and valid * 100 >= 95 * pairs)
            if eligible
            else None
        ),
    )
