"""Incremental per-contract BTC15 settlement store (Stage 2, offline/shadow).

Reuses merged `kxbtc15m_evidence`, `kxbtc15m_label_history`, and
`kxbtc15m_tick_reader`. Stores one chronological settlement history per contract
retaining late corrections with receipt time, counts unique finalized contracts
and unmatched decisions separately, preserves last-good generations on empty or
failed runs, exposes stale/failed status independently, and never synthesizes
provenance from legacy flags.
"""

from __future__ import annotations

import fcntl
import json
import os
import re
import sqlite3
import stat
from collections import defaultdict
from contextlib import contextmanager
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

from kxbtc15m_depth import atomic_json
from kxbtc15m_evidence import envelope_valid, unique_verified, verified
from kxbtc15m_label_history import STEP, canonical, fingerprint
from kxbtc15m_quotes import positive, utc
from kxbtc15m_settlement_adapter import PageCaptureResult, normalize_finalized_market
from kxbtc15m_tick_reader import scan

SCHEMA = "btc15.settlement.store.v2"
STATUS_SCHEMA = "btc15.settlement.status.v2"
DEFAULT_MAX_AGE = timedelta(minutes=30)

_DB_SCHEMA = """
CREATE TABLE IF NOT EXISTS generations(
  id INTEGER PRIMARY KEY,
  start_utc TEXT NOT NULL,
  cutoff_utc TEXT NOT NULL,
  harvest_state TEXT NOT NULL,
  producer TEXT NOT NULL,
  raw_count INTEGER NOT NULL,
  accepted_count INTEGER NOT NULL,
  rejected_count INTEGER NOT NULL,
  is_good INTEGER NOT NULL,
  errors_json TEXT NOT NULL,
  created_utc TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS contract_settlements(
  ticker TEXT NOT NULL,
  fact_digest TEXT NOT NULL,
  correction_seq INTEGER NOT NULL,
  first_received_utc TEXT NOT NULL,
  latest_received_utc TEXT NOT NULL,
  finalized_at TEXT NOT NULL,
  close_time TEXT NOT NULL,
  strike TEXT NOT NULL,
  expiration_value TEXT NOT NULL,
  result TEXT NOT NULL,
  first_generation INTEGER NOT NULL,
  payload_json TEXT NOT NULL,
  PRIMARY KEY(ticker, fact_digest)
) WITHOUT ROWID;
CREATE TABLE IF NOT EXISTS receipt_history(
  generation INTEGER NOT NULL,
  position INTEGER NOT NULL,
  ticker TEXT,
  fact_digest TEXT,
  received_utc TEXT NOT NULL,
  page_digest TEXT NOT NULL,
  status TEXT NOT NULL,
  reason TEXT,
  PRIMARY KEY(generation, position)
) WITHOUT ROWID;
CREATE TABLE IF NOT EXISTS versions(
  digest TEXT PRIMARY KEY,
  payload TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS inventory(
  generation INTEGER NOT NULL,
  root TEXT NOT NULL,
  name TEXT NOT NULL,
  size INTEGER,
  digest TEXT,
  reason TEXT,
  stamp TEXT,
  PRIMARY KEY(generation, root, name)
) WITHOUT ROWID;
CREATE TABLE IF NOT EXISTS legacy_imports(
  digest TEXT PRIMARY KEY,
  provenance TEXT NOT NULL CHECK(provenance = 'legacy_unverified'),
  counts_as_edge_evidence INTEGER NOT NULL CHECK(counts_as_edge_evidence = 0),
  payload_json TEXT NOT NULL
);
"""


def _ensure_private_state_dir(folder: Path) -> None:
    folder.mkdir(mode=0o700, parents=True, exist_ok=True)
    if folder.is_symlink() or folder.resolve() != folder.absolute():
        raise ValueError("unsafe_state_dir")
    st = os.lstat(folder)
    if not stat.S_ISDIR(st.st_mode) or st.st_uid != os.getuid() or st.st_mode & 0o077:
        raise ValueError("private_state_dir_required")


@contextmanager
def open_store(state_dir: Path, *, create: bool = True):
    if create:
        _ensure_private_state_dir(state_dir)
    elif state_dir.is_symlink() or not state_dir.is_dir() or state_dir.resolve() != state_dir.absolute():
        raise ValueError("unsafe_state_dir")
    db_path = state_dir / "settlement-v2.sqlite"
    if not create and not db_path.exists():
        raise FileNotFoundError(f"missing_store:{db_path}")
    if db_path.is_symlink() or (db_path.exists() and not db_path.is_file()):
        raise ValueError("unsafe_database")
    flags = (os.O_CREAT | os.O_RDWR if create else os.O_RDONLY) | os.O_NOFOLLOW
    fd = os.open(db_path, flags, 0o600)
    try:
        st = os.fstat(fd)
        if (
            not stat.S_ISREG(st.st_mode)
            or st.st_uid != os.getuid()
            or st.st_nlink != 1
            or st.st_mode & 0o077
        ):
            raise ValueError("unsafe_database")
    finally:
        os.close(fd)
    db = sqlite3.connect(db_path, timeout=0)
    try:
        if create:
            db.executescript(_DB_SCHEMA)
        yield db
    finally:
        db.close()


def _validate_roots(state_dir: Path, roots: dict[str, Path]) -> None:
    if not roots or not all(re.fullmatch(r"[a-z][a-z0-9_-]{0,31}", alias) for alias in roots):
        raise ValueError("invalid_root_alias")
    resolved_roots = [p.resolve() for p in roots.values()]
    if len(set(resolved_roots)) != len(resolved_roots):
        raise ValueError("duplicate_root_paths")
    resolved_state = state_dir.resolve()
    if any(resolved_state.is_relative_to(r) for r in resolved_roots):
        raise ValueError("state_dir_must_be_outside_decision_roots")


def import_legacy_rows(state_dir: Path, rows: list[dict[str, Any]]) -> int:
    """Quarantine untrusted legacy rows. Never grants edge provenance or settlement authority."""
    inserted = 0
    with open_store(state_dir) as db:
        with db:
            for row in rows:
                text = canonical(row)
                cur = db.execute(
                    "INSERT OR IGNORE INTO legacy_imports VALUES (?, 'legacy_unverified', 0, ?)",
                    (fingerprint(text), text),
                )
                inserted += cur.rowcount
    return inserted


def _inventory_root(db: sqlite3.Connection, generation: int, alias: str, path: Path) -> tuple[int, dict[str, int]]:
    reused: dict[str, str] = {}
    rejected: dict[str, int] = defaultdict(int)

    def known(name: str, stamp: str) -> bool:
        row = db.execute(
            """SELECT digest FROM inventory
               WHERE generation=? AND root=? AND name=? AND stamp=? AND reason IS NULL""",
            (generation - 1, alias, name, stamp),
        ).fetchone()
        if row and row[0]:
            reused[name] = row[0]
            return True
        return False

    for item in scan(path, known=known):
        digest = item.digest or reused.get(item.name)
        if item.payload is not None and digest:
            db.execute("INSERT OR IGNORE INTO versions VALUES (?, ?)", (digest, canonical(item.payload)))
        if item.reason:
            rejected[item.reason] += 1
        db.execute(
            "INSERT INTO inventory VALUES (?, ?, ?, ?, ?, ?, ?)",
            (generation, alias, item.name, item.size, digest, item.reason, item.fingerprint),
        )
    return len(reused), dict(rejected)


def _load_decisions_as_of(
    db: sqlite3.Connection,
    generation: int,
    root_alias: str | None,
    start: datetime,
    cutoff: datetime,
) -> tuple[list[dict[str, Any]], set[str]]:
    """Return `(verified_rows, all_decision_tickers)` strictly within `[start, cutoff)`."""
    query = """SELECT v.payload FROM inventory i JOIN versions v USING(digest)
               WHERE i.generation=? AND i.reason IS NULL AND (? IS NULL OR i.root=?)"""
    verified_rows: list[dict[str, Any]] = []
    all_tickers: set[str] = set()
    for (text,) in db.execute(query, (generation, root_alias, root_alias)):
        payload = json.loads(text)
        try:
            payload_ts = utc(payload["timestamp"])
        except (KeyError, ValueError, TypeError, OverflowError):
            continue
        if payload_ts >= cutoff:
            continue
        for row in payload.get("decisions", []):
            ticker = row.get("contract_ticker")
            if isinstance(ticker, str) and ticker.startswith("KXBTC15M-"):
                close_raw = row.get("close_time_utc")
                if close_raw is not None:
                    try:
                        close_dt = utc(close_raw)
                        if start < close_dt <= cutoff:
                            all_tickers.add(ticker)
                    except (ValueError, TypeError, OverflowError):
                        pass
                else:
                    if start <= payload_ts < cutoff:
                        all_tickers.add(ticker)
        if not envelope_valid(payload):
            continue
        row = payload["decisions"][0]
        if not verified(row):
            continue
        try:
            opened = utc(row["open_time_utc"])
            close = utc(row["close_time_utc"])
            decision_ts = utc(row["timestamp"])
        except (KeyError, ValueError, TypeError, OverflowError):
            continue
        if start <= opened and close == opened + STEP and opened <= decision_ts < close <= cutoff:
            verified_rows.append(row)
    return verified_rows, all_tickers


def _reconcile_as_of(
    db: sqlite3.Connection,
    generation: int,
    start: datetime,
    cutoff: datetime,
    root_alias: str | None = None,
) -> dict[str, Any]:
    facts_by_ticker: dict[str, list[dict[str, Any]]] = defaultdict(list)
    for ticker, first_rec, payload_json in db.execute(
        """SELECT ticker, first_received_utc, payload_json FROM contract_settlements
           WHERE first_generation <= ? ORDER BY first_received_utc, correction_seq""",
        (generation,),
    ):
        if utc(first_rec) >= cutoff:
            continue
        fact = json.loads(payload_json)
        if start < utc(fact["close_time"]) <= cutoff:
            facts_by_ticker[ticker].append(fact)

    verified_rows, all_decision_tickers = _load_decisions_as_of(db, generation, root_alias, start, cutoff)
    deduped = unique_verified(verified_rows)
    colliding_obs = {r["observation_id"] for r in verified_rows} - {r["observation_id"] for r in deduped}

    matched_contracts: set[str] = set()
    conflict_contracts: set[str] = {t for t, flist in facts_by_ticker.items() if len(flist) > 1}
    late_correction_contracts = set(conflict_contracts)
    verified_decision_tickers: set[str] = set()
    matched_days: set[str] = set()

    for row in deduped:
        ticker = row["contract_ticker"]
        verified_decision_tickers.add(ticker)
        found = facts_by_ticker.get(ticker, [])
        if not found:
            continue
        if (
            len(found) != 1
            or utc(found[0]["close_time"]) != utc(row["close_time_utc"])
            or positive(found[0]["floor_strike"]) != positive(row["target_price"])
        ):
            conflict_contracts.add(ticker)
            continue
        matched_contracts.add(ticker)
        matched_days.add(utc(row["timestamp"]).date().isoformat())

    matched_contracts -= conflict_contracts
    finalized_tickers = set(facts_by_ticker.keys())
    unmatched_decisions = (all_decision_tickers | verified_decision_tickers) - finalized_tickers
    unmatched_outcomes = finalized_tickers - matched_contracts - conflict_contracts
    legacy_count = db.execute("SELECT COUNT(*) FROM legacy_imports").fetchone()[0]

    return {
        "unique_finalized_contracts": len(finalized_tickers),
        "decision_contracts": len(all_decision_tickers | verified_decision_tickers),
        "verified_ticks_before_dedup": len(verified_rows),
        "verified_observations": len(deduped),
        "verified_days": len({utc(r["timestamp"]).date().isoformat() for r in deduped}),
        "matched_contracts": len(matched_contracts),
        "matched_days": len(matched_days),
        "unmatched_decisions": len(unmatched_decisions),
        "unmatched_outcomes": len(unmatched_outcomes),
        "late_correction_contracts": len(late_correction_contracts),
        "conflicts": len(conflict_contracts),
        "conflicting_observations": len(colliding_obs),
        "legacy_quarantined_rows": legacy_count,
    }


def _ingest_capture(
    db: sqlite3.Connection,
    generation: int,
    capture: PageCaptureResult,
) -> tuple[int, int]:
    accepted = 0
    rejected = 0
    for pos, (raw_market, received, page_digest) in enumerate(capture.rows):
        norm, reason = normalize_finalized_market(raw_market, received)
        if norm is None:
            db.execute(
                "INSERT INTO receipt_history VALUES (?, ?, ?, ?, ?, ?, 'rejected', ?)",
                (
                    generation,
                    pos,
                    raw_market.get("ticker") if isinstance(raw_market, dict) else None,
                    None,
                    utc(received).isoformat(),
                    page_digest,
                    reason or "rejected",
                ),
            )
            rejected += 1
            continue

        fact_text = canonical(norm)
        fact_digest = fingerprint(fact_text)
        ticker = norm["ticker"]
        rec_iso = utc(received).isoformat()
        db.execute(
            "INSERT INTO receipt_history VALUES (?, ?, ?, ?, ?, ?, 'accepted', NULL)",
            (generation, pos, ticker, fact_digest, rec_iso, page_digest),
        )
        existing = db.execute(
            "SELECT first_received_utc, latest_received_utc FROM contract_settlements WHERE ticker=? AND fact_digest=?",
            (ticker, fact_digest),
        ).fetchone()
        if existing is not None:
            new_first = min(existing[0], rec_iso)
            new_latest = max(existing[1], rec_iso)
            db.execute(
                """UPDATE contract_settlements
                   SET first_received_utc=?, latest_received_utc=?
                   WHERE ticker=? AND fact_digest=?""",
                (new_first, new_latest, ticker, fact_digest),
            )
        else:
            seq_row = db.execute(
                "SELECT COALESCE(MAX(correction_seq), 0) + 1 FROM contract_settlements WHERE ticker=?",
                (ticker,),
            ).fetchone()
            db.execute(
                """INSERT INTO contract_settlements
                   (ticker, fact_digest, correction_seq, first_received_utc, latest_received_utc,
                    finalized_at, close_time, strike, expiration_value, result, first_generation, payload_json)
                   VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)""",
                (
                    ticker,
                    fact_digest,
                    int(seq_row[0]),
                    rec_iso,
                    rec_iso,
                    norm["finalized_at"],
                    norm["close_time"],
                    norm["floor_strike"],
                    norm["expiration_value"],
                    norm["result"],
                    generation,
                    fact_text,
                ),
            )
        accepted += 1
    return accepted, rejected


def _read_json_if_exists(path: Path, *, max_bytes: int = 2 * 1024 * 1024) -> dict[str, Any] | None:
    try:
        fd = os.open(path, os.O_RDONLY | os.O_NOFOLLOW)
    except OSError:
        return None
    try:
        with os.fdopen(fd, "rb") as stream:
            st = os.fstat(fd)
            if not stat.S_ISREG(st.st_mode) or st.st_uid != os.getuid() or st.st_nlink != 1:
                return None
            raw = stream.read(max_bytes + 1)
        if len(raw) > max_bytes:
            return None
        data = json.loads(raw.decode("utf-8"))
        return data if isinstance(data, dict) else None
    except (OSError, ValueError, UnicodeDecodeError):
        return None


def sync_generation(
    *,
    state_dir: Path,
    roots: dict[str, Path],
    capture: PageCaptureResult,
    start: str | datetime,
    cutoff: str | datetime,
    producer: str,
) -> dict[str, Any]:
    """Run one atomic incremental reconciliation generation.

    Preserves `last_good.json` whenever the harvest is empty, partial, failed,
    repeated_cursor, page_limit, or invalid_response. Always records the latest
    attempt independently in `latest_status.json`.
    """
    if not re.fullmatch(r"[0-9a-f]{7,64}|fixture|synthetic", producer):
        raise ValueError("invalid_producer")
    start_dt, cutoff_dt = utc(start), utc(cutoff)
    if start_dt >= cutoff_dt:
        raise ValueError("invalid_interval")
    _validate_roots(state_dir, roots)

    with open_store(state_dir) as db:
        lock_fd = os.open(state_dir / "writer.lock", os.O_RDWR | os.O_CREAT | os.O_NOFOLLOW, 0o600)
        with os.fdopen(lock_fd, "r+b") as lock:
            lock_st = os.fstat(lock_fd)
            if (
                not stat.S_ISREG(lock_st.st_mode)
                or lock_st.st_uid != os.getuid()
                or lock_st.st_nlink != 1
                or lock_st.st_mode & 0o077
            ):
                raise ValueError("unsafe_writer_lock")
            fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
            now_iso = datetime.now(UTC).isoformat()

            with db:
                db.execute("BEGIN IMMEDIATE")
                gen_id = db.execute(
                    """INSERT INTO generations
                       (start_utc, cutoff_utc, harvest_state, producer, raw_count,
                        accepted_count, rejected_count, is_good, errors_json, created_utc)
                       VALUES (?, ?, ?, ?, ?, 0, 0, 0, '[]', ?)""",
                    (
                        start_dt.isoformat(),
                        cutoff_dt.isoformat(),
                        capture.state,
                        producer,
                        len(capture.rows),
                        now_iso,
                    ),
                ).lastrowid
                accepted, rejected = _ingest_capture(db, gen_id, capture)

                cached: dict[str, int] = {}
                root_rejections: dict[str, dict[str, int]] = {}
                for alias, root_path in sorted(roots.items()):
                    reused_count, rej_map = _inventory_root(db, gen_id, alias, root_path)
                    cached[alias] = reused_count
                    root_rejections[alias] = rej_map

                combined = _reconcile_as_of(db, gen_id, start_dt, cutoff_dt, None)
                per_root = {
                    alias: _reconcile_as_of(db, gen_id, start_dt, cutoff_dt, alias)
                    for alias in sorted(roots)
                }

                errors = list(capture.errors)
                if capture.state != "exhausted":
                    errors.append(f"harvest_{capture.state}")
                if combined["unique_finalized_contracts"] == 0:
                    errors.append("no_finalized_contracts")
                if any("root_unavailable" in rej for rej in root_rejections.values()):
                    errors.append("root_unavailable")

                # Good generation requires exhausted harvest, at least one accepted fact in
                # THIS generation (never relying on stale DB rows), zero capture errors, and
                # zero unavailable roots. Empty/partial/failed/all-rejected runs NEVER overwrite last_good.
                fatal_states = {"empty", "partial", "request_failed", "repeated_cursor", "page_limit", "invalid_response"}
                is_good = (
                    capture.state == "exhausted"
                    and capture.state not in fatal_states
                    and not capture.errors
                    and accepted > 0
                    and combined["unique_finalized_contracts"] > 0
                    and not any(e == "root_unavailable" for e in errors)
                )

                db.execute(
                    """UPDATE generations
                       SET accepted_count=?, rejected_count=?, is_good=?, errors_json=?
                       WHERE id=?""",
                    (accepted, rejected, int(is_good), json.dumps(errors), gen_id),
                )

            report = {
                "schema": SCHEMA,
                "generation": gen_id,
                "created_utc": now_iso,
                "producer": producer,
                "start_utc": start_dt.isoformat(),
                "cutoff_utc": cutoff_dt.isoformat(),
                "harvest_state": capture.state,
                "is_good": is_good,
                "raw_fetched": len(capture.rows),
                "accepted_facts": accepted,
                "rejected_facts": rejected,
                "cached_files": cached,
                "root_rejections": root_rejections,
                "combined": combined,
                "roots": per_root,
                "errors": errors,
                "approved_for_execution": False,
                "live_orders": "DENIED",
            }
            gen_path = state_dir / f"gen-{gen_id}.json"
            atomic_json(gen_path, report)
            gen_digest = fingerprint(gen_path.read_text(encoding="utf-8"))

            if is_good:
                atomic_json(
                    state_dir / "last_good.json",
                    {
                        "schema": SCHEMA,
                        "generation": gen_id,
                        "cutoff_utc": cutoff_dt.isoformat(),
                        "digest": gen_digest,
                        "updated_utc": now_iso,
                    },
                )

            atomic_json(
                state_dir / "latest_status.json",
                {
                    "schema": STATUS_SCHEMA,
                    "latest_generation": gen_id,
                    "latest_cutoff_utc": cutoff_dt.isoformat(),
                    "latest_harvest_state": capture.state,
                    "latest_is_good": is_good,
                    "latest_errors": errors,
                    "latest_digest": gen_digest,
                    "updated_utc": now_iso,
                    "approved_for_execution": False,
                },
            )
            return report


def contract_history(state_dir: Path, ticker: str) -> list[dict[str, Any]]:
    """Return full chronological settlement history for one contract (including late corrections)."""
    with open_store(state_dir, create=False) as db:
        rows = db.execute(
            """SELECT first_received_utc, latest_received_utc, finalized_at,
                      close_time, strike, expiration_value, result, first_generation, fact_digest
               FROM contract_settlements
               WHERE ticker=?
               ORDER BY first_received_utc ASC, first_generation ASC, fact_digest ASC""",
            (ticker,),
        ).fetchall()
    return [
        {
            "ticker": ticker,
            "correction_seq": idx,
            "first_received_utc": r[0],
            "latest_received_utc": r[1],
            "finalized_at": r[2],
            "close_time": r[3],
            "floor_strike": r[4],
            "expiration_value": r[5],
            "result": r[6],
            "first_generation": r[7],
            "fact_digest": r[8],
        }
        for idx, r in enumerate(rows, start=1)
    ]


def read_status(
    state_dir: Path,
    now: str | datetime | None = None,
    *,
    max_age: timedelta = DEFAULT_MAX_AGE,
) -> dict[str, Any]:
    """Read current sync status independently of preserved last-good generation."""
    now_dt = utc(now or datetime.now(UTC))
    latest = _read_json_if_exists(state_dir / "latest_status.json")
    last_good_ref = _read_json_if_exists(state_dir / "last_good.json")

    if latest is None and last_good_ref is None:
        return {
            "schema": STATUS_SCHEMA,
            "status": "unavailable",
            "stale": True,
            "last_good_generation": None,
            "last_good_cutoff_utc": None,
            "last_good_age_seconds": None,
            "last_good_summary": None,
            "latest_attempt_generation": None,
            "latest_attempt_state": None,
            "latest_attempt_errors": ["no_status_recorded"],
            "approved_for_execution": False,
        }

    last_good_summary: dict[str, Any] | None = None
    last_good_age_s: float | None = None
    last_good_gen: int | None = None
    last_good_cutoff: str | None = None
    stale = True
    if last_good_ref is not None:
        gen_num = last_good_ref.get("generation")
        if type(gen_num) is int and gen_num >= 1:
            gen_path = state_dir / f"gen-{gen_num}.json"
            gen_data = _read_json_if_exists(gen_path)
            if gen_data is not None and gen_data.get("is_good") is True:
                try:
                    raw_gen = gen_path.read_text(encoding="utf-8")
                    actual_digest = fingerprint(raw_gen)
                    verified_cutoff = str(gen_data["cutoff_utc"])
                    age = now_dt - utc(verified_cutoff)
                except (OSError, ValueError, KeyError, TypeError, OverflowError, UnicodeDecodeError):
                    actual_digest = ""
                    verified_cutoff = ""
                    age = None
                if actual_digest == last_good_ref.get("digest") and age is not None:
                    last_good_gen = gen_num
                    last_good_cutoff = verified_cutoff
                    last_good_age_s = round(age.total_seconds(), 3)
                    stale = age < timedelta(0) or age > max_age
                    last_good_summary = gen_data.get("combined")

    latest_good = bool(latest and latest.get("latest_is_good") is True)
    latest_errors = list(latest.get("latest_errors", [])) if latest else ["latest_status_missing"]
    if last_good_gen is None:
        overall = "failed"
    elif not latest_good:
        overall = "degraded"
    elif stale:
        overall = "stale"
    else:
        overall = "healthy"

    return {
        "schema": STATUS_SCHEMA,
        "status": overall,
        "stale": stale,
        "last_good_generation": last_good_gen,
        "last_good_cutoff_utc": last_good_cutoff,
        "last_good_age_seconds": last_good_age_s,
        "last_good_summary": last_good_summary,
        "latest_attempt_generation": latest.get("latest_generation") if latest else None,
        "latest_attempt_state": latest.get("latest_harvest_state") if latest else None,
        "latest_attempt_is_good": latest_good,
        "latest_attempt_cutoff_utc": latest.get("latest_cutoff_utc") if latest else None,
        "latest_attempt_errors": latest_errors,
        "approved_for_execution": False,
    }


__all__ = [
    "SCHEMA",
    "STATUS_SCHEMA",
    "DEFAULT_MAX_AGE",
    "open_store",
    "import_legacy_rows",
    "sync_generation",
    "contract_history",
    "read_status",
]
