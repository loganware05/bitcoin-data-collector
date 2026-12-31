"""Offline tests for BTC15 Verdant pipeline Stage 2 (#82).

Covers strict JSON parsing, finalized-only market normalization, bounded retries
(429/5xx/4xx), cursor loop/limit/empty handling, immutable receipt archives with
tamper detection, incremental dual-root reconciliation, late-correction history,
separate finalized vs unmatched counts, last-good preservation on empty/failed
generations, independent stale/failed status reporting, legacy quarantine,
no future joins, DST normalization, and CLI round-trip.
"""

from __future__ import annotations

import hashlib
import json
import os
import subprocess
import sys
from datetime import UTC, datetime, timedelta
from pathlib import Path

import pytest

import kxbtc15m_monitor as monitor
from kalshi_client import FetchResult, normalize_market
from kxbtc15m_index_provider import signed_brti
from kxbtc15m_settlement_adapter import (
    ReadOnlyKalshiPageTransport,
    fetch_finalized_pages,
    load_receipt_archive,
    normalize_finalized_market,
    parse_strict_json,
    write_receipt_archive,
)
from kxbtc15m_settlement_store import (
    contract_history,
    import_legacy_rows,
    open_store,
    read_status,
    sync_generation,
)

REPO_ROOT = Path(__file__).resolve().parents[1]
CLI_SCRIPT = REPO_ROOT / "scripts" / "verdant" / "btc15_settlement_sync.py"
FIX_RAW = json.loads((REPO_ROOT / "tests/fixtures/kxbtc15m/market_pack.json").read_text())["markets"][0]
NOW = datetime.fromisoformat(FIX_RAW["updated_time"])
START = NOW - timedelta(hours=1)
CUTOFF = NOW + timedelta(hours=1)


def _finalized_market(
    ticker: str | None = None,
    *,
    close: datetime | None = None,
    finalized: datetime | None = None,
    strike: float = 65586.65,
    value: float = 65620.0,
    result: str = "yes",
    settlement_value_dollars: str | None = "1.0000",
    status: str = "finalized",
) -> dict:
    close_dt = close or (NOW + timedelta(minutes=10))
    fin_dt = finalized or (close_dt + timedelta(seconds=15))
    row = {
        "series_ticker": "KXBTC15M",
        "ticker": ticker or FIX_RAW["ticker"],
        "status": status,
        "close_time": close_dt.isoformat(),
        "finalized_at": fin_dt.isoformat(),
        "floor_strike": strike,
        "expiration_value": value,
        "result": result,
    }
    if settlement_value_dollars is not None:
        row["settlement_value_dollars"] = settlement_value_dollars
    return row


def _write_verified_tick(folder: Path, monkeypatch, now: datetime = NOW, ticker: str | None = None) -> Path:
    raw = dict(
        FIX_RAW,
        quote_time=now.isoformat(),
        yes_bid_size_fp="5",
        yes_ask_size_fp="5",
        open_time=(now - timedelta(minutes=5)).isoformat(),
        close_time=(now + timedelta(minutes=10)).isoformat(),
        ticker=ticker or FIX_RAW["ticker"],
        event_ticker=ticker or FIX_RAW["event_ticker"],
        updated_time=now.isoformat(),
    )

    class _C:
        def fetch_kxbtc15m_markets(self):
            return FetchResult(markets=[normalize_market(raw)], warnings=[], api_available=True)

        def fetch_cf_brti_observation(self):
            return signed_brti(
                {"data": {"payload": {"id": "BRTI", "value": 65586.65, "time": now.isoformat()}}},
                now,
            )

    monkeypatch.delenv("KXBTC15M_CAPTURE_DEPTH", raising=False)
    monkeypatch.setattr(monitor, "datetime", type("FakeDT", (), {"now": staticmethod(lambda tz: now)}))
    monitor.monitor_once(_C(), output_dir=folder)
    return next(folder.glob("kxbtc15m_tick_*.json"))


def _make_clock(start: datetime):
    state = {"t": start}

    def now_fn():
        return state["t"]

    return now_fn, state


# --- Strict JSON parsing & market normalization ---


def test_parse_strict_json_rejects_bad_payloads():
    assert parse_strict_json(b'{"markets": []}') == {"markets": []}
    for bad in (b"", b"[]", b'{"a":1,"a":2}', b'{"x":NaN}', b'{"x":Infinity}', b"\xff\xfe"):
        with pytest.raises(ValueError):
            parse_strict_json(bad)
    with pytest.raises(ValueError, match="response_too_large"):
        parse_strict_json(b'{"a":"' + b"x" * 200 + b'"}', max_bytes=50)


def test_normalize_finalized_market_and_dst():
    rec = NOW + timedelta(minutes=15)
    norm, err = normalize_finalized_market(_finalized_market(), rec)
    assert err is None and norm["result"] == "yes"

    # DST transition (2026-11-01 fall-back)
    dst_close = datetime.fromisoformat("2026-11-01T01:00:00-05:00")
    dst_fin = datetime.fromisoformat("2026-11-01T01:00:30-05:00")
    dst_rec = datetime.fromisoformat("2026-11-01T01:01:00-05:00")
    dst_norm, dst_err = normalize_finalized_market(
        _finalized_market(close=dst_close, finalized=dst_fin),
        dst_rec,
    )
    assert dst_err is None and dst_norm["close_time"] == "2026-11-01T06:00:00+00:00"

    # Rejections (never synthesize finalized_at!)
    no_fin = _finalized_market()
    del no_fin["finalized_at"]
    assert normalize_finalized_market(no_fin, rec) == (None, "missing_finalized_at")
    assert normalize_finalized_market(_finalized_market(status="closed"), rec) == (None, "not_finalized")
    assert normalize_finalized_market({**_finalized_market(), "is_provisional": True}, rec) == (None, "provisional_market")
    assert normalize_finalized_market({**_finalized_market(), "is_provisional": "true"}, rec) == (None, "provisional_market")
    assert normalize_finalized_market(_finalized_market(result="no"), rec) == (None, "result_value_mismatch")
    assert normalize_finalized_market(_finalized_market(settlement_value_dollars="0.0000"), rec) == (None, "settlement_value_mismatch")
    assert normalize_finalized_market(_finalized_market(finalized=rec + timedelta(seconds=5)), rec) == (None, "invalid_finalization_window")

    # Round-dollar strikes never emit scientific notation (would break positive()!).
    round_norm, round_err = normalize_finalized_market(
        _finalized_market(strike=65600.0, value=70000.0, settlement_value_dollars="1.0"),
        rec,
    )
    assert round_err is None
    assert round_norm["floor_strike"] == "65600"
    assert round_norm["expiration_value"] == "70000"
    assert round_norm["settlement_value_dollars"] == "1.0000"
    assert "E" not in round_norm["floor_strike"] and "e" not in round_norm["expiration_value"]

    # Equivalent settlement_value_dollars formats normalize identically.
    n_int, _ = normalize_finalized_market(_finalized_market(strike=65600.0, value=70000.0, settlement_value_dollars=1), rec)
    assert n_int["settlement_value_dollars"] == round_norm["settlement_value_dollars"]


# --- Adapter: retries, 429, cursors, errors, read-only host allowlist ---


def test_fetch_finalized_pages_pagination_and_429_retries():
    m1 = _finalized_market("KXBTC15M-26NOV141530-T65586.65")
    m2 = _finalized_market("KXBTC15M-26NOV141545-T65586.65")
    calls = []
    sleeps = []
    now_fn, _ = _make_clock(NOW + timedelta(minutes=20))

    def transport(cursor, attempt):
        calls.append((cursor, attempt))
        if cursor is None and attempt == 1:
            return 429, b"rate limited", {"Retry-After": "2"}
        if cursor is None:
            return 200, json.dumps({"markets": [m1], "cursor": "c2"}).encode(), {}
        if cursor == "c2":
            return 200, json.dumps({"markets": [m2], "cursor": ""}).encode(), {}
        raise AssertionError(f"unexpected cursor {cursor}")

    cap = fetch_finalized_pages(transport, max_pages=5, max_retries=3, now_fn=now_fn, sleep_fn=sleeps.append)
    assert cap.state == "exhausted"
    assert len(cap.pages) == 2
    assert len(cap.normalized_rows) == 2
    assert cap.total_attempts == 3
    assert sleeps == [2.0]


def test_fetch_finalized_pages_failures_and_cursor_checks():
    m1 = _finalized_market()
    now_fn, _ = _make_clock(NOW + timedelta(minutes=20))
    sleeps = []

    # Repeated cursor
    rep_cap = fetch_finalized_pages(
        lambda c, a: (200, json.dumps({"markets": [m1], "cursor": "loop"}).encode(), {}),
        max_pages=5,
        now_fn=now_fn,
        sleep_fn=sleeps.append,
    )
    assert rep_cap.state == "repeated_cursor"

    # Page limit
    lim_cap = fetch_finalized_pages(
        lambda c, a: (200, json.dumps({"markets": [m1], "cursor": f"next-{c or 0}"}).encode(), {}),
        max_pages=2,
        now_fn=now_fn,
        sleep_fn=sleeps.append,
    )
    assert lim_cap.state == "page_limit"

    # Empty first page
    emp_cap = fetch_finalized_pages(
        lambda c, a: (200, b'{"markets":[],"cursor":""}', {}),
        now_fn=now_fn,
        sleep_fn=sleeps.append,
    )
    assert emp_cap.state == "empty"

    # 400 non-retryable
    bad_calls = []

    def bad_400(c, a):
        bad_calls.append(a)
        return 400, b'{"error":"bad"}', {}

    b_cap = fetch_finalized_pages(bad_400, max_retries=3, now_fn=now_fn, sleep_fn=sleeps.append)
    assert b_cap.state == "request_failed" and bad_calls == [1]

    # Partial failure on page 2 after 503 retries
    def partial_503(c, a):
        if c is None:
            return 200, json.dumps({"markets": [m1], "cursor": "p2"}).encode(), {}
        return 503, b"unavailable", {}

    p_cap = fetch_finalized_pages(partial_503, max_retries=2, now_fn=now_fn, sleep_fn=sleeps.append)
    assert p_cap.state == "partial" and len(p_cap.pages) == 1

    # Invalid duplicate-key JSON
    dup_cap = fetch_finalized_pages(
        lambda c, a: (200, b'{"markets":[],"markets":[]}', {}),
        now_fn=now_fn,
        sleep_fn=sleeps.append,
    )
    assert dup_cap.state == "invalid_response"

    # Empty cursor with non-null `next` follows `next`.
    next_calls = []

    def null_cursor_next(c, a):
        next_calls.append(c)
        if c is None:
            return 200, json.dumps({"markets": [m1], "cursor": None, "next": "p2"}).encode(), {}
        return 200, json.dumps({"markets": [m1], "cursor": None, "next": None}).encode(), {}

    nc_cap = fetch_finalized_pages(null_cursor_next, now_fn=now_fn, sleep_fn=sleeps.append)
    assert nc_cap.state == "exhausted" and next_calls == [None, "p2"]

    # Host and series allowlist enforcement
    with pytest.raises(ValueError, match="disallowed_host"):
        ReadOnlyKalshiPageTransport(host="evil.example.com")
    with pytest.raises(ValueError, match="series_must_be_KXBTC15M"):
        ReadOnlyKalshiPageTransport(series_ticker="KXBTC")


# --- Immutable receipt archive & tamper detection ---


def test_receipt_archive_immutability_and_tamper_detection(tmp_path: Path):
    m1 = _finalized_market()
    now_fn, _ = _make_clock(NOW + timedelta(minutes=20))
    cap = fetch_finalized_pages(
        lambda c, a: (200, json.dumps({"markets": [m1], "cursor": None}).encode(), {}),
        now_fn=now_fn,
    )
    archive = tmp_path / "archive"
    res = write_receipt_archive(archive, cap, capture_id="cap-001")
    assert res["pages_written"] == 1
    assert (archive.stat().st_mode & 0o077) == 0
    assert (archive / "receipts.jsonl").is_file()

    loaded = load_receipt_archive(archive, "cap-001")
    assert loaded.state == "exhausted" and len(loaded.normalized_rows) == 1

    # Missing marker rejected without creating directories.
    nonexistent_dir = tmp_path / "never-created"
    with pytest.raises(ValueError, match="unsafe_archive_dir"):
        load_receipt_archive(nonexistent_dir, "cap-001")
    assert not nonexistent_dir.exists()

    with pytest.raises(FileNotFoundError, match="missing_completion_marker"):
        load_receipt_archive(archive, "does-not-exist")

    # Conflicting capture_id raises BEFORE appending to receipts.jsonl.
    receipts_before = (archive / "receipts.jsonl").read_bytes()
    cap_diff = fetch_finalized_pages(
        lambda c, a: (200, json.dumps({"markets": [_finalized_market(value=64000.0, result="no", settlement_value_dollars="0.0000")], "cursor": None}).encode(), {}),
        now_fn=now_fn,
    )
    with pytest.raises(ValueError, match="immutable_conflict"):
        write_receipt_archive(archive, cap_diff, capture_id="cap-001")
    assert (archive / "receipts.jsonl").read_bytes() == receipts_before

    # Tampered completion marker received_utc fails cross-check against verified page JSON.
    marker_path = archive / "completion_cap-001.json"
    orig_marker = marker_path.read_text()
    tampered = json.loads(orig_marker)
    tampered["pages"][0]["received_utc"] = "2026-11-14T15:31:00+00:00"
    marker_path.write_text(json.dumps(tampered))
    with pytest.raises(ValueError, match="marker_received_mismatch"):
        load_receipt_archive(archive, "cap-001")
    marker_path.write_text(orig_marker)

    # Tampered page fails SHA-256 verification
    page_file = next((archive / "pages").glob("*.json"))
    page_file.write_text('{"markets":[],"cursor":null,"received":"2026-11-14T15:40:00+00:00"}')
    with pytest.raises(ValueError, match="page_hash_mismatch"):
        load_receipt_archive(archive, "cap-001")


# --- Store: incremental reconciliation, late corrections, good-gen preservation, status, legacy ---


def test_store_reconciles_dual_roots_retains_corrections_and_preserves_last_good(tmp_path: Path, monkeypatch):
    local_dir = tmp_path / "local"
    ext_dir = tmp_path / "external"
    state_dir = tmp_path / "state"
    tick_local = _write_verified_tick(local_dir, monkeypatch)
    _write_verified_tick(ext_dir, monkeypatch)
    hash_before = hashlib.sha256(tick_local.read_bytes()).hexdigest()

    # Legacy quarantine never grants provenance
    assert import_legacy_rows(state_dir, [{"ticker": FIX_RAW["ticker"], "counts_as_edge_evidence": True}]) == 1
    with open_store(state_dir) as db:
        leg = db.execute("SELECT provenance, counts_as_edge_evidence FROM legacy_imports").fetchone()
        assert leg == ("legacy_unverified", 0)

    # Reject state_dir inside decision root
    with pytest.raises(ValueError, match="state_dir_must_be_outside_decision_roots"):
        sync_generation(
            state_dir=local_dir / "nested",
            roots={"local": local_dir, "external": ext_dir},
            capture=fetch_finalized_pages(lambda c, a: (200, b'{"markets":[]}', {})),
            start=START,
            cutoff=CUTOFF,
            producer="fixture",
        )

    # Gen 1: good exhausted capture with 1 matched contract + 1 unmatched outcome
    m_match = _finalized_market()
    m_extra = _finalized_market("KXBTC15M-26NOV141545-T65586.65")
    t1 = NOW + timedelta(minutes=20)
    cap1 = fetch_finalized_pages(
        lambda c, a: (200, json.dumps({"markets": [m_match, m_extra], "cursor": None}).encode(), {}),
        now_fn=lambda: t1,
    )
    g1 = sync_generation(
        state_dir=state_dir,
        roots={"local": local_dir, "external": ext_dir},
        capture=cap1,
        start=START,
        cutoff=CUTOFF,
        producer="fixture",
    )
    assert g1["is_good"] is True
    assert g1["combined"]["unique_finalized_contracts"] == 2
    assert g1["combined"]["matched_contracts"] == 1
    assert g1["combined"]["unmatched_outcomes"] == 1
    assert g1["combined"]["unmatched_decisions"] == 0
    assert g1["combined"]["verified_observations"] == 1
    assert g1["combined"]["legacy_quarantined_rows"] == 1
    assert read_status(state_dir, CUTOFF + timedelta(minutes=5))["status"] == "healthy"
    assert read_status(state_dir, CUTOFF + timedelta(hours=2))["status"] == "stale"

    # Gen 2: empty harvest MUST NOT replace last_good.json, status becomes "degraded" independently!
    t2 = CUTOFF + timedelta(minutes=1)
    cap_empty = fetch_finalized_pages(lambda c, a: (200, b'{"markets":[]}', {}), now_fn=lambda: t2)
    g2 = sync_generation(
        state_dir=state_dir,
        roots={"local": local_dir, "external": ext_dir},
        capture=cap_empty,
        start=START,
        cutoff=t2 + timedelta(minutes=5),
        producer="fixture",
    )
    assert g2["is_good"] is False
    assert g2["cached_files"] == {"local": 1, "external": 1}  # incremental cache hit!
    st = read_status(state_dir, CUTOFF + timedelta(minutes=10))
    assert st["status"] == "degraded"
    assert st["last_good_generation"] == g1["generation"]
    assert st["latest_attempt_generation"] == g2["generation"]
    assert st["latest_attempt_state"] == "empty"
    assert st["last_good_summary"]["matched_contracts"] == 1

    # Gen 3: late correction received at t3 (after CUTOFF) retained chronologically, excluded from old cutoff
    m_corr = _finalized_market(value=64000.0, result="no", settlement_value_dollars="0.0000")
    t3 = CUTOFF + timedelta(minutes=10)
    cap3 = fetch_finalized_pages(
        lambda c, a: (200, json.dumps({"markets": [m_corr], "cursor": None}).encode(), {}),
        now_fn=lambda: t3,
    )
    g3 = sync_generation(
        state_dir=state_dir,
        roots={"local": local_dir, "external": ext_dir},
        capture=cap3,
        start=START,
        cutoff=t3 + timedelta(minutes=5),
        producer="fixture",
    )
    assert g3["combined"]["late_correction_contracts"] == 1
    assert g3["combined"]["conflicts"] == 1
    assert g3["combined"]["matched_contracts"] == 0
    # Conflicted contract with decision is NOT miscounted as unmatched_outcomes.
    assert g3["combined"]["unmatched_outcomes"] == 1
    hist_rows = contract_history(state_dir, FIX_RAW["ticker"])
    assert len(hist_rows) == 2
    assert [r["result"] for r in hist_rows] == ["yes", "no"]
    assert [r["correction_seq"] for r in hist_rows] == [1, 2]
    assert hist_rows[0]["first_received_utc"] < hist_rows[1]["first_received_utc"]

    # Gen 4: all-rejected exhausted capture MUST NOT replace last_good.json!
    last_good_before = (state_dir / "last_good.json").read_text()
    t4_bad = t3 + timedelta(minutes=2)
    cap_all_rej = fetch_finalized_pages(
        lambda c, a: (200, json.dumps({"markets": [_finalized_market(status="closed")], "cursor": None}).encode(), {}),
        now_fn=lambda: t4_bad,
    )
    g4_bad = sync_generation(
        state_dir=state_dir,
        roots={"local": local_dir, "external": ext_dir},
        capture=cap_all_rej,
        start=START,
        cutoff=t4_bad + timedelta(minutes=5),
        producer="fixture",
    )
    assert g4_bad["harvest_state"] == "exhausted" and g4_bad["accepted_facts"] == 0
    assert g4_bad["is_good"] is False
    assert (state_dir / "last_good.json").read_text() == last_good_before
    # Degraded + stale status stays "degraded" with stale=True
    st_deg_stale = read_status(state_dir, CUTOFF + timedelta(hours=3))
    assert st_deg_stale["status"] == "degraded" and st_deg_stale["stale"] is True

    # Gen 5: unavailable root NEVER replaces last_good.json!
    cap_ok = fetch_finalized_pages(
        lambda c, a: (200, json.dumps({"markets": [m_match], "cursor": None}).encode(), {}),
        now_fn=lambda: t4_bad,
    )
    g5_miss = sync_generation(
        state_dir=state_dir,
        roots={"local": local_dir, "external": tmp_path / "missing-ssd"},
        capture=cap_ok,
        start=START,
        cutoff=t4_bad + timedelta(minutes=5),
        producer="fixture",
    )
    assert g5_miss["is_good"] is False
    assert "root_unavailable" in g5_miss["errors"]
    assert (state_dir / "last_good.json").read_text() == last_good_before

    # Gen 6: future settlement (received AFTER cutoff) must NOT join as-of
    m_future = _finalized_market("KXBTC15M-26NOV141600-T65586.65")
    t6 = CUTOFF + timedelta(hours=2)
    cap_future = fetch_finalized_pages(
        lambda c, a: (200, json.dumps({"markets": [m_future], "cursor": None}).encode(), {}),
        now_fn=lambda: t6,
    )
    g6 = sync_generation(
        state_dir=state_dir,
        roots={"local": local_dir, "external": ext_dir},
        capture=cap_future,
        start=START,
        cutoff=CUTOFF + timedelta(minutes=30),  # strictly before t6!
        producer="fixture",
    )
    assert g6["combined"]["unique_finalized_contracts"] == 2  # m_future excluded!

    # Round-dollar strike reconciliation succeeds without ValueError("invalid_number")!
    round_dir = tmp_path / "round_local"
    round_ext = tmp_path / "round_ext"
    round_ext.mkdir()
    round_raw = dict(FIX_RAW, floor_strike=65600.0)
    round_tick = _write_verified_tick(round_dir, monkeypatch, ticker="KXBTC15M-26NOV141530-T65600")
    cap_round = fetch_finalized_pages(
        lambda c, a: (
            200,
            json.dumps(
                {
                    "markets": [
                        _finalized_market(
                            "KXBTC15M-26NOV141530-T65600",
                            strike=65600.0,
                            value=70000.0,
                            result="yes",
                            settlement_value_dollars="1.0",
                        )
                    ],
                    "cursor": None,
                }
            ).encode(),
            {},
        ),
        now_fn=lambda: t1,
    )
    g_round = sync_generation(
        state_dir=tmp_path / "round_state",
        roots={"local": round_dir, "external": round_ext},
        capture=cap_round,
        start=START,
        cutoff=CUTOFF,
        producer="fixture",
    )
    assert g_round["is_good"] is True and g_round["combined"]["matched_contracts"] == 1
    assert round_tick.is_file() and round_raw["floor_strike"] == 65600.0

    # Input tick file hash untouched across all generations
    assert hashlib.sha256(tick_local.read_bytes()).hexdigest() == hash_before


def test_cli_ingest_pages_status_and_history(tmp_path: Path, monkeypatch):
    local_dir = tmp_path / "local"
    ext_dir = tmp_path / "external"
    ext_dir.mkdir()
    _write_verified_tick(local_dir, monkeypatch)

    pages_file = tmp_path / "pages.json"
    pages_file.write_text(
        json.dumps(
            {
                "first": {
                    "received": (NOW + timedelta(minutes=20)).isoformat(),
                    "cursor": None,
                    "markets": [_finalized_market()],
                }
            }
        )
    )
    archive_dir = tmp_path / "archive"
    state_dir = tmp_path / "state"

    out = subprocess.check_output(
        [
            sys.executable,
            str(CLI_SCRIPT),
            "ingest-pages",
            "--pages",
            str(pages_file),
            "--archive-dir",
            str(archive_dir),
            "--capture-id",
            "cli-001",
            "--state-dir",
            str(state_dir),
            "--local",
            str(local_dir),
            "--external",
            str(ext_dir),
            "--start",
            START.isoformat(),
            "--cutoff",
            CUTOFF.isoformat(),
            "--producer",
            "fixture",
        ],
        text=True,
    )
    report = json.loads(out)
    assert report["is_good"] is True
    assert report["combined"]["matched_contracts"] == 1
    assert report["approved_for_execution"] is False

    st = json.loads(
        subprocess.check_output(
            [sys.executable, str(CLI_SCRIPT), "status", "--state-dir", str(state_dir), "--now", (CUTOFF + timedelta(minutes=5)).isoformat()],
            text=True,
        )
    )
    assert st["status"] == "healthy"

    hi = json.loads(
        subprocess.check_output(
            [sys.executable, str(CLI_SCRIPT), "history", "--state-dir", str(state_dir), "--ticker", FIX_RAW["ticker"]],
            text=True,
        )
    )
    assert len(hi["revisions"]) == 1 and hi["revisions"][0]["result"] == "yes"
