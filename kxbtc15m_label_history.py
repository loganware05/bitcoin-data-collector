"""Offline shadow history. Never opens a tracker, trial journal or production label file."""

from collections import defaultdict
from contextlib import contextmanager
from dataclasses import dataclass
from datetime import timedelta
import hashlib
import json
import os
from pathlib import Path
import re
import sqlite3

from kxbtc15m_evidence import envelope_valid, unique_verified, verified
from kxbtc15m_quotes import positive, utc
from kxbtc15m_tick_reader import scan

STEP = timedelta(minutes=15)

SCHEMA = """
CREATE TABLE IF NOT EXISTS generations(
 id INTEGER PRIMARY KEY, start TEXT NOT NULL, cutoff TEXT NOT NULL, harvest TEXT NOT NULL, raw_count INTEGER NOT NULL);
CREATE TABLE IF NOT EXISTS versions(
 digest TEXT PRIMARY KEY, payload TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS inventory(
 generation INTEGER, root TEXT, name TEXT, size INTEGER, digest TEXT, reason TEXT, stamp TEXT,
 PRIMARY KEY(generation,root,name)) WITHOUT ROWID;
CREATE TABLE IF NOT EXISTS facts(
 digest TEXT PRIMARY KEY, ticker TEXT, received TEXT, payload TEXT, first_generation INTEGER);
CREATE TABLE IF NOT EXISTS fetch_log(
 generation INTEGER, position INTEGER, digest TEXT, receipt TEXT, state TEXT,
 PRIMARY KEY(generation,position)) WITHOUT ROWID;
CREATE TABLE IF NOT EXISTS imports(
 digest TEXT PRIMARY KEY, payload TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS matches(
 generation INTEGER, ticker TEXT, observation TEXT, state TEXT,
 PRIMARY KEY(generation,ticker,observation)) WITHOUT ROWID;
"""


@contextmanager
def history(folder: Path):
    folder.mkdir(mode=0o700, parents=True, exist_ok=True)
    if (
        folder.resolve() != folder.absolute()
        or folder.stat().st_uid != os.getuid()
        or folder.stat().st_mode & 0o077
    ):
        raise ValueError("private local folder required")
    path = folder / "shadow-v1.sqlite"
    if path.is_symlink() or (path.exists() and not path.is_file()):
        raise ValueError("unsafe database")
    fd = os.open(path, os.O_CREAT | os.O_RDWR | os.O_NOFOLLOW, 0o600)
    os.close(fd)
    if not path.is_file() or path.stat().st_nlink != 1 or path.stat().st_mode & 0o077:
        raise ValueError("unsafe database")
    db = sqlite3.connect(path, timeout=0)
    try:
        db.executescript(SCHEMA)
        yield db
    finally:
        db.close()


def canonical(obj):
    return json.dumps(obj, sort_keys=True, allow_nan=False, separators=(",", ":"))


def fingerprint(text):
    return hashlib.sha256(text.encode()).hexdigest()


def stage_legacy(db, rows):
    """Untrusted historical rows have no authority, even if formatted like new facts."""
    with db:
        for row in rows:
            text = canonical(row)
            db.execute(
                "INSERT OR IGNORE INTO imports VALUES (?,?)", (fingerprint(text), text)
            )


@dataclass(frozen=True)
class Harvest:
    rows: list
    state: str


def pages(fetch, limit=5):
    """Injected adapter returns (markets, next cursor, recorded receipt UTC)."""
    seen = set()
    rows = []
    cursor = None
    for _ in range(limit):
        try:
            batch, nxt, received = fetch(cursor)
            receipt = utc(received).isoformat()
            if not isinstance(batch, list) or not all(
                isinstance(m, dict) for m in batch
            ):
                raise ValueError
            if nxt is not None and not isinstance(nxt, str):
                raise ValueError
        except (RuntimeError, OSError, ValueError, TypeError, KeyError, OverflowError):
            return Harvest(rows, "partial" if rows else "request_failed")
        if not batch:
            return Harvest(rows, "partial" if rows or nxt else "empty")
        rows.extend((m, receipt) for m in batch)
        if not nxt:
            return Harvest(rows, "exhausted")
        if nxt in seen:
            return Harvest(rows, "repeated_cursor")
        seen.add(nxt)
        cursor = nxt
    return Harvest(rows, "page_limit")


def _fact(m, received):
    ticker = m["ticker"]
    if (
        not isinstance(ticker, str)
        or not re.fullmatch(r"KXBTC15M-[A-Z0-9.-]+", ticker)
        or m["series_ticker"] != "KXBTC15M"
        or m["status"] != "finalized"
    ):
        raise ValueError
    close = utc(m["close_time"])
    finalized = utc(m["finalized_at"])
    strike = positive(m["floor_strike"])
    value = positive(m["expiration_value"])
    if not close <= finalized <= utc(received) or m["result"] != (
        "yes" if value >= strike else "no"
    ):
        raise ValueError
    return dict(
        ticker=ticker,
        close=close.isoformat(),
        strike=str(strike.normalize()),
        value=str(value.normalize()),
        result=m["result"],
        finalized=finalized.isoformat(),
    )


def _ingest(db, generation, harvest):
    rejected = 0
    for position, (m, received) in enumerate(harvest.rows):
        try:
            fact = _fact(m, received)
        except (KeyError, ValueError, TypeError, OverflowError):
            db.execute(
                "INSERT INTO fetch_log VALUES(?,?,?,?,?)",
                (generation, position, None, received, "rejected"),
            )
            rejected += 1
            continue
        text = canonical(fact)
        db.execute(
            "INSERT INTO fetch_log VALUES(?,?,?,?,?)",
            (generation, position, fingerprint(text), received, "accepted"),
        )
        db.execute(
            "INSERT OR IGNORE INTO facts VALUES(?,?,?,?,?)",
            (
                fingerprint(text),
                fact["ticker"],
                utc(received).isoformat(),
                text,
                generation,
            ),
        )
    return rejected


def _inventory(db, generation, alias, path):
    if not re.fullmatch("[a-z][a-z0-9_-]{0,31}", alias):
        raise ValueError("root alias")
    previous = dict()

    def known(name, stamp):
        row = db.execute(
            "SELECT digest FROM inventory WHERE generation=? AND root=? AND name=? AND stamp=? AND reason IS NULL",
            (generation - 1, alias, name, stamp),
        ).fetchone()
        if row:
            previous[name] = row[0]
        return bool(row)

    for item in scan(path, known=known):
        digest = item.digest or previous.get(item.name)
        if item.payload is not None:
            db.execute(
                "INSERT OR IGNORE INTO versions VALUES(?,?)",
                (digest, canonical(item.payload)),
            )
        db.execute(
            "INSERT INTO inventory VALUES(?,?,?,?,?,?,?)",
            (
                generation,
                alias,
                item.name,
                item.size,
                digest,
                item.reason,
                item.fingerprint,
            ),
        )
    return len(previous)


def _decisions(db, generation, root, start, cutoff):
    query = """SELECT v.payload FROM inventory i JOIN versions v USING(digest)
        WHERE i.generation=? AND i.reason IS NULL AND (? IS NULL OR i.root=?)"""
    for (text,) in db.execute(query, (generation, root, root)):
        payload = json.loads(text)
        if not envelope_valid(payload):
            continue
        row = payload["decisions"][0]
        if not verified(row):
            continue
        opened = utc(row["open_time_utc"])
        close = utc(row["close_time_utc"])
        if (
            start <= opened
            and close == opened + STEP
            and opened <= utc(row["timestamp"]) < close <= cutoff
            and utc(payload["timestamp"]) < cutoff
        ):
            yield row


def reconcile(db, generation, start, root=None, *, persist=False):
    """As-of join over one frozen scan. Never use future corrections or later generations."""
    cutoff = utc(
        db.execute(
            "SELECT cutoff FROM generations WHERE id=?", (generation,)
        ).fetchone()[0]
    )
    start = utc(start)
    if start >= cutoff:
        raise ValueError("interval")
    facts = defaultdict(list)
    for ticker, received, text in db.execute(
        "SELECT ticker,received,payload FROM facts WHERE first_generation<=?",
        (generation,),
    ):
        if utc(received) >= cutoff:
            continue
        fact = json.loads(text)
        if start < utc(fact["close"]) <= cutoff:
            facts[ticker].append(fact)
    rows = list(_decisions(db, generation, root, start, cutoff))
    valid = unique_verified(rows)
    collisions = {r["observation_id"] for r in rows} - {
        r["observation_id"] for r in valid
    }
    matched = set()
    conflicts = set()
    days = set()
    results = []
    for row in valid:
        ticker = row["contract_ticker"]
        found = facts.get(ticker, [])
        state = "pending"
        if found:
            if (
                len(found) != 1
                or utc(found[0]["close"]) != utc(row["close_time_utc"])
                or positive(found[0]["strike"]) != positive(row["target_price"])
            ):
                conflicts.add(ticker)
                state = "conflicting"
            else:
                matched.add(ticker)
                state = "matched"
        results.append((ticker, row, state))
    matched -= conflicts
    for ticker, row, state in results:
        if ticker in conflicts:
            state = "conflicting"
        if state == "matched":
            days.add(utc(row["timestamp"]).date())
        if persist:
            db.execute(
                "INSERT INTO matches VALUES(?,?,?,?)",
                (generation, ticker, row["observation_id"], state),
            )
    return dict(
        verified_ticks_before_dedup=len(rows),
        verified_observations=len(valid),
        verified_days=len({utc(r["timestamp"]).date() for r in valid}),
        matched_days=len(days),
        matched_contracts=len(matched),
        finalized_contracts=len(facts),
        unmatched_outcomes=len(set(facts) - matched),
        conflicts=len(conflicts | {k for k, v in facts.items() if len(v) > 1}),
        conflicting_observations=len(collisions),
        pending_contracts=len({t for t, r, s in results if s == "pending"}),
    )


def refresh(db, roots, harvest, start, cutoff):
    """A single transaction owns a generation, including failures observed in the inputs."""
    if not roots:
        raise ValueError("expected roots required")
    with db:
        db.execute("BEGIN IMMEDIATE")
        generation = db.execute(
            "INSERT INTO generations(start,cutoff,harvest,raw_count) VALUES(?,?,?,?)",
            (
                utc(start).isoformat(),
                utc(cutoff).isoformat(),
                harvest.state,
                len(harvest.rows),
            ),
        ).lastrowid
        rejected = _ingest(db, generation, harvest)
        cached = {
            alias: _inventory(db, generation, alias, path)
            for alias, path in roots.items()
        }
        combined = reconcile(db, generation, start, persist=True)
        return dict(
            generation=generation,
            cached=cached,
            rejected_facts=rejected,
            combined=combined,
            roots={alias: reconcile(db, generation, start, alias) for alias in roots},
        )
