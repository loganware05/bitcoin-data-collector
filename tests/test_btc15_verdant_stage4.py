"""Offline tests for `signed_brti` live parser fix and Stage 4 WS v2 book recorder (#86)."""

from __future__ import annotations

import json
import subprocess
import sys
from datetime import UTC, datetime, timedelta
from pathlib import Path

import pytest

from kxbtc15m_index_provider import counts_as_edge_evidence, signed_brti
from kxbtc15m_spool import close_active_segment, iter_records
from kxbtc15m_ws_recorder import (
    BookStreamProcessor,
    WS_EVENT_SCHEMA,
    record_frame_to_spool,
    validate_ws_subscription,
)

REPO_ROOT = Path(__file__).resolve().parents[1]
CLI_SCRIPT = REPO_ROOT / "scripts" / "verdant" / "btc15_ws_recorder.py"
TICKER = "KXBTC15M-26DEC310030-T65586.65"
T0 = datetime(2026, 12, 31, 0, 15, 0, tzinfo=UTC)


# --- signed_brti live response fix ---


def test_signed_brti_live_shape_requires_request_id_and_preserves_guards():
    now = T0 + timedelta(seconds=5)
    live_reply = {
        "data": {
            "serverTime": (now - timedelta(milliseconds=300)).isoformat(),
            "payload": [
                {"value": "49775.39", "time": int((now - timedelta(seconds=10)).timestamp() * 1000)},
                {"value": "49998.28", "time": int((now - timedelta(seconds=1)).timestamp() * 1000)},
            ],
        }
    }
    # Without request_id, legacy strictness remains unchanged (rejects missing echoed id).
    strict_q = signed_brti(live_reply, now)
    assert strict_q.value is None and strict_q.source == "unavailable"

    # With request_id="BRTI" (verified client GET ?id=BRTI), accepts fresh 1s sample!
    live_q = signed_brti(live_reply, now, request_id="BRTI")
    assert live_q.source == "cf_benchmarks"
    assert live_q.instrument == "BRTI"
    assert live_q.value == 49998.28
    assert counts_as_edge_evidence(live_q, now=now) is True

    # Conflicting echoed id is STILL rejected even with request_id="BRTI".
    bad_id = {"data": {"id": "ETH", "payload": live_reply["data"]["payload"]}}
    assert signed_brti(bad_id, now, request_id="BRTI").value is None

    # Empty payload, avg_60s (on row OR body!), type!="value" (on body!), future/stale timestamps are STILL rejected.
    assert signed_brti({"data": {"payload": []}}, now, request_id="BRTI").value is None
    assert (
        signed_brti(
            {"data": {"type": "avg_60s", "payload": [{"value": "50000", "time": int(now.timestamp() * 1000)}]}},
            now,
            request_id="BRTI",
        ).value
        is None
    )
    assert (
        signed_brti(
            {"data": {"avg_60s": "50000", "payload": [{"value": "50000", "time": int(now.timestamp() * 1000)}]}},
            now,
            request_id="BRTI",
        ).value
        is None
    )
    assert (
        signed_brti(
            {"data": {"payload": [{"value": "50000", "time": int(now.timestamp() * 1000), "avg_60s": 50000}]}},
            now,
            request_id="BRTI",
        ).value
        is None
    )
    stale_reply = {"data": {"payload": [{"value": "50000", "time": int((now - timedelta(seconds=45)).timestamp() * 1000)}]}}
    assert signed_brti(stale_reply, now, request_id="BRTI").value is None
    future_reply = {"data": {"payload": [{"value": "50000", "time": int((now + timedelta(seconds=5)).timestamp() * 1000)}]}}
    assert signed_brti(future_reply, now, request_id="BRTI").value is None


# --- WS subscription allowlist ---


def test_validate_ws_subscription_read_only():
    validate_ws_subscription("api.elections.kalshi.com", ["orderbook_delta", "ticker"], [TICKER])
    for bad_ch in (["fill"], ["order"], ["orderbook_delta", "fill"], []):
        with pytest.raises(ValueError, match="disallowed_ws_channel"):
            validate_ws_subscription("api.elections.kalshi.com", bad_ch, [TICKER])
    with pytest.raises(ValueError, match="disallowed_ws_host"):
        validate_ws_subscription("evil.example.com", ["ticker"], [TICKER])
    with pytest.raises(ValueError, match="invalid_kxbtc15m_tickers"):
        validate_ws_subscription("api.elections.kalshi.com", ["ticker"], ["KXBTC-OTHER"])
    with pytest.raises(ValueError, match="invalid_kxbtc15m_tickers"):
        validate_ws_subscription("api.elections.kalshi.com", ["ticker"], ["KXBTC15M-.."])
    # Empty generators rejected!
    with pytest.raises(ValueError, match="disallowed_ws_channel"):
        validate_ws_subscription("api.elections.kalshi.com", (x for x in ()), [TICKER])


# --- Sequenced order book, gaps, resets, tapered deci-cent, 1s fillability ---


def test_ws_book_sequence_tapered_ticks_gaps_and_fillability(tmp_path: Path):
    spool = tmp_path / "spool"
    proc = BookStreamProcessor()

    # 1. Delta before snapshot triggers resubscribe
    ev0 = record_frame_to_spool(
        proc,
        spool,
        {"type": "orderbook_delta", "sid": 1, "seq": 1, "msg": {"market_ticker": TICKER, "side": "yes", "price_dollars": "0.0950", "delta_fp": "10"}},
        received_utc=T0,
        min_free_bytes=0,
    )
    assert ev0["event_kind"] == "delta_before_snapshot"
    assert ev0["resubscribe_required"] is True
    assert proc.book_at_or_before(TICKER, T0) is None

    # 2. Baseline snapshot with tapered deci-cent levels (0.0990 and 0.9010!)
    snap_ts = T0 + timedelta(seconds=1)
    ev1 = record_frame_to_spool(
        proc,
        spool,
        {
            "type": "orderbook_snapshot",
            "sid": 1,
            "seq": 10,
            "msg": {
                "market_ticker": TICKER,
                "yes_dollars": [["0.0990", "5"], ["0.4800", "4"]],
                "no_dollars": [["0.4600", "3"], ["0.4500", "5"]],
            },
        },
        received_utc=snap_ts,
        clock_offset_s=0.005,
        min_free_bytes=0,
    )
    assert ev1["event_kind"] == "orderbook_snapshot"
    assert ev1["baseline_established"] is True
    assert ev1["clock_valid"] is True

    # 3. Sequential delta seq=11 updates no_bid 0.4600 -> +2 = 5 contracts
    d1_ts = T0 + timedelta(seconds=2)
    ev2 = record_frame_to_spool(
        proc,
        spool,
        {
            "type": "orderbook_delta",
            "sid": 1,
            "seq": 11,
            "msg": {"market_ticker": TICKER, "side": "no", "price_dollars": "0.4600", "delta_fp": "2"},
        },
        received_utc=d1_ts,
        min_free_bytes=0,
    )
    assert ev2["event_kind"] == "orderbook_delta"
    # At d1_ts, buying 5 YES fills at yes_ask = 1 - 0.46 = 0.54 (all 5 contracts!)
    fill_yes = proc.estimate_fill(TICKER, "YES", 5, at_ts=d1_ts)
    assert fill_yes["fillable"] is True and fill_yes["vwap_dollars"] == 0.54 and fill_yes["seq"] == 11
    # Buying 6 YES walks both no_bid levels: 5 @ 0.54 + 1 @ 0.55 = 3.25 / 6 = 0.541667
    fill_walk = proc.estimate_fill(TICKER, "YES", 6, at_ts=d1_ts)
    assert fill_walk["fillable"] is True and fill_walk["levels_used"] == 2
    assert fill_walk["vwap_dollars"] == pytest.approx(3.25 / 6, abs=1e-5)
    # Buying 5 NO walks yes_bids: 4 @ 0.52 + 1 @ 0.9010 = 2.981 / 5 = 0.5962
    fill_no = proc.estimate_fill(TICKER, "NO", 5, at_ts=d1_ts)
    assert fill_no["fillable"] is True and fill_no["vwap_dollars"] == pytest.approx(2.981 / 5, abs=1e-5)

    # 4. Sequence gap (seq=13 skipping 12) clears baseline & forces resubscribe!
    gap_ts = T0 + timedelta(seconds=3)
    ev_gap = record_frame_to_spool(
        proc,
        spool,
        {
            "type": "orderbook_delta",
            "sid": 1,
            "seq": 13,
            "msg": {"market_ticker": TICKER, "side": "yes", "price_dollars": "0.4800", "delta_fp": "1"},
        },
        received_utc=gap_ts,
        min_free_bytes=0,
    )
    assert ev_gap["event_kind"] == "sequence_gap"
    assert ev_gap["resubscribe_required"] is True
    assert ev_gap["detail"] == {"expected_seq": 12, "received_seq": 13}
    assert proc.estimate_fill(TICKER, "YES", 1, at_ts=gap_ts)["fillable"] is False
    assert proc.estimate_fill(TICKER, "YES", 1, at_ts=gap_ts)["reason"] == "no_continuous_baseline"
    # Historical lookup strictly BEFORE gap still works!
    assert proc.estimate_fill(TICKER, "YES", 1, at_ts=d1_ts)["fillable"] is True

    # 5. Crossed-book snapshot rejected & invalidates
    ev_cross = record_frame_to_spool(
        proc,
        spool,
        {
            "type": "orderbook_snapshot",
            "sid": 1,
            "seq": 20,
            "msg": {"market_ticker": TICKER, "yes_dollars": [["0.5500", "2"]], "no_dollars": [["0.4600", "2"]]},
        },
        received_utc=T0 + timedelta(seconds=4),
        min_free_bytes=0,
    )
    assert ev_cross["event_kind"] == "crossed_book"
    assert ev_cross["resubscribe_required"] is True

    # 6. Fresh ticker event carries real source_ts_utc
    ev_tick = record_frame_to_spool(
        proc,
        spool,
        {
            "type": "ticker",
            "msg": {
                "market_ticker": TICKER,
                "ts": int((T0 + timedelta(seconds=5)).timestamp() * 1000),
                "yes_bid_dollars": "0.4800",
                "yes_ask_dollars": "0.5400",
            },
        },
        received_utc=T0 + timedelta(seconds=5),
        min_free_bytes=0,
    )
    assert ev_tick["event_kind"] == "ticker" and ev_tick["source_ts_utc"] is not None

    # 7. Connection reset clears books
    ev_rst = record_frame_to_spool(
        proc,
        spool,
        {"type": "connection_reset"},
        received_utc=T0 + timedelta(seconds=6),
        min_free_bytes=0,
    )
    assert ev_rst["event_kind"] == "connection_reset" and ev_rst["resubscribe_required"] is True

    # Verify all events landed intact in Stage 3 spool
    close_active_segment(spool)
    spooled = list(iter_records(spool, verify_hashes=True))
    assert len(spooled) == 7
    assert all(r["payload"]["schema"] == WS_EVENT_SCHEMA for r in spooled)
    assert all(r["payload"]["approved_for_execution"] is False for r in spooled)


def test_ws_cli_replay_and_storage_sizing(tmp_path: Path):
    inp = tmp_path / "ws.jsonl"
    lines = [
        {
            "received_utc": T0.isoformat(),
            "frame": {
                "type": "orderbook_snapshot",
                "sid": 1,
                "seq": 1,
                "msg": {"market_ticker": TICKER, "yes_dollars": [["0.4800", "5"]], "no_dollars": [["0.4600", "5"]]},
            },
        },
        {
            "received_utc": (T0 + timedelta(seconds=1)).isoformat(),
            "frame": {
                "type": "orderbook_delta",
                "sid": 1,
                "seq": 2,
                "msg": {"market_ticker": TICKER, "side": "yes", "price_dollars": "0.4800", "delta_fp": "-1"},
            },
        },
    ]
    inp.write_text("\n".join(json.dumps(x) for x in lines) + "\n")

    rep = json.loads(
        subprocess.check_output(
            [sys.executable, str(CLI_SCRIPT), "replay-check", "--input", str(inp), "--spool-dir", str(tmp_path / "sp")],
            text=True,
        )
    )
    assert rep["snapshots"] == 1 and rep["deltas"] == 1 and rep["sequence_gaps"] == 0
    assert rep["approved_for_execution"] is False

    sz = json.loads(
        subprocess.check_output(
            [sys.executable, str(CLI_SCRIPT), "measure-storage", "--input", str(inp), "--duration-seconds", "2"],
            text=True,
        )
    )
    assert sz["bytes_per_second"] > 0 and sz["est_bytes_per_day"] > 0


def test_ws_adversarial_regressions():
    from decimal import Decimal

    proc = BookStreamProcessor()
    # 1. Valid snapshot on sid=1, seq=10
    ev = proc.process_frame(
        {
            "type": "orderbook_snapshot",
            "sid": 1,
            "seq": 10,
            "msg": {"market_ticker": TICKER, "yes_dollars": [["0.4800", "5"]], "no_dollars": [["0.4600", "5"]]},
        },
        received_utc=T0,
    )
    assert ev["baseline_established"] is True
    # Decimal quantity accepted in estimate_fill
    assert proc.estimate_fill(TICKER, "YES", Decimal("3"), at_ts=T0)["fillable"] is True

    # 2. Out-of-order receipt rejected cleanly
    ooo = proc.process_frame(
        {"type": "orderbook_delta", "sid": 1, "seq": 11, "msg": {"market_ticker": TICKER, "side": "yes", "price_dollars": "0.4800", "delta_fp": "1"}},
        received_utc=T0 - timedelta(seconds=1),
    )
    assert ooo["reason"] == "out_of_order_receipt"

    # 3. missing_monitor_marker invalidates active _SidBook so subsequent delta cannot resurrect baseline!
    mm = proc.process_frame({"type": "missing_monitor_marker", "ticker": TICKER}, received_utc=T0 + timedelta(seconds=1))
    assert mm["resubscribe_required"] is True
    post_mm = proc.process_frame(
        {"type": "orderbook_delta", "sid": 1, "seq": 11, "msg": {"market_ticker": TICKER, "side": "yes", "price_dollars": "0.4800", "delta_fp": "1"}},
        received_utc=T0 + timedelta(seconds=2),
    )
    assert post_mm["event_kind"] == "delta_before_snapshot"
    assert proc.book_at_or_before(TICKER, T0 + timedelta(seconds=2)) is None

    # 4. Stale snapshot seq rejected
    stale_snap = proc.process_frame(
        {
            "type": "orderbook_snapshot",
            "sid": 1,
            "seq": 9,
            "msg": {"market_ticker": TICKER, "yes_dollars": [["0.4800", "5"]], "no_dollars": [["0.4600", "5"]]},
        },
        received_utc=T0 + timedelta(seconds=3),
    )
    assert stale_snap["event_kind"] == "stale_snapshot_seq"

    # 5. Conflicting dual-unit price in delta rejected
    proc.process_frame(
        {
            "type": "orderbook_snapshot",
            "sid": 1,
            "seq": 20,
            "msg": {"market_ticker": TICKER, "yes_dollars": [["0.4800", "5"]], "no_dollars": [["0.4600", "5"]]},
        },
        received_utc=T0 + timedelta(seconds=4),
    )
    bad_dual = proc.process_frame(
        {
            "type": "orderbook_delta",
            "sid": 1,
            "seq": 21,
            "msg": {"market_ticker": TICKER, "side": "yes", "price_dollars": "0.4800", "price": 49, "delta_fp": "1"},
        },
        received_utc=T0 + timedelta(seconds=5),
    )
    assert bad_dual["event_kind"] == "invalid_delta"

    # 6. NaN float in ticker sanitized (never crashes allow_nan=False spool write)
    ev_t = proc.process_frame(
        {"type": "ticker", "msg": {"market_ticker": TICKER, "yes_bid_dollars": float("nan")}},
        received_utc=T0 + timedelta(seconds=6),
    )
    assert ev_t["detail"]["yes_bid_dollars"] is None

    # 7. Returned book copy is isolated from caller mutation
    proc.process_frame(
        {
            "type": "orderbook_snapshot",
            "sid": 1,
            "seq": 30,
            "msg": {"market_ticker": TICKER, "yes_dollars": [["0.4800", "5"]], "no_dollars": [["0.4600", "5"]]},
        },
        received_utc=T0 + timedelta(seconds=7),
    )
    snap_copy = proc.book_at_or_before(TICKER, T0 + timedelta(seconds=7))
    snap_copy["has_baseline"] = False
    assert proc.book_at_or_before(TICKER, T0 + timedelta(seconds=7))["has_baseline"] is True
