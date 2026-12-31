"""Offline unit tests for scripts/verdant/btc15_ws_pilot.py and WS _sign_path fix."""

from __future__ import annotations

import importlib.util
from collections import Counter
from datetime import UTC, datetime, timedelta
from pathlib import Path
from unittest.mock import patch

import pytest

from kalshi_client import KalshiClient, KalshiClientConfig
from kxbtc15m_ws_recorder import BookStreamProcessor

_SCRIPT_PATH = Path(__file__).resolve().parents[1] / "scripts" / "verdant" / "btc15_ws_pilot.py"
_SPEC = importlib.util.spec_from_file_location("btc15_ws_pilot", _SCRIPT_PATH)
assert _SPEC and _SPEC.loader
pilot = importlib.util.module_from_spec(_SPEC)
_SPEC.loader.exec_module(pilot)


def test_validate_duration_seconds() -> None:
    assert pilot.validate_duration_seconds(1) == 1.0
    assert pilot.validate_duration_seconds(90) == 90.0
    assert pilot.validate_duration_seconds(3600) == 3600.0
    for bad in (0, -5, 3601, float("inf"), float("nan"), True, False):
        with pytest.raises(ValueError):
            pilot.validate_duration_seconds(bad)


def test_ws_headers_kwarg_handles_both_versions() -> None:
    hdrs = {"KALSHI-ACCESS-KEY": "dummy"}

    def v13(uri: str, extra_headers: dict | None = None) -> None:
        pass

    def v14(uri: str, additional_headers: dict | None = None) -> None:
        pass

    def unsupported(uri: str) -> None:
        pass

    assert pilot.ws_headers_kwarg(v13, hdrs) == {"extra_headers": hdrs}
    assert pilot.ws_headers_kwarg(v14, hdrs) == {"additional_headers": hdrs}
    with pytest.raises(RuntimeError):
        pilot.ws_headers_kwarg(unsupported, hdrs)


def test_sign_path_ws_v2_and_rest() -> None:
    with patch("kalshi_client._load_env"):
        client = KalshiClient(KalshiClientConfig())
    assert client._sign_path("/trade-api/ws/v2") == "/trade-api/ws/v2"
    assert client._sign_path("/trade-api/ws/v2?foo=bar") == "/trade-api/ws/v2"
    assert client._sign_path("/markets") == "/trade-api/v2/markets"
    assert client._sign_path("/trade-api/v2/cfbenchmarks/values?id=BRTI") == "/trade-api/v2/cfbenchmarks/values"


def test_resubscribe_commands_and_control_frames() -> None:
    seq = iter([10, 11, 12])
    cmds = pilot.build_resubscribe_commands(lambda: next(seq), sid=7, ticker="KXBTC15M-26DEC310130-30")
    assert cmds == [
        {"id": 10, "cmd": "unsubscribe", "params": {"sids": [7]}},
        {
            "id": 11,
            "cmd": "subscribe",
            "params": {"channels": ["orderbook_delta"], "market_tickers": ["KXBTC15M-26DEC310130-30"]},
        },
    ]

    sid_info: dict = {}
    acks: Counter = Counter()
    errors: list = []
    assert pilot._handle_control_frame(
        {"type": "subscribed", "msg": {"channel": "orderbook_delta", "sid": 7}},
        sid_info,
        acks,
        errors,
    )
    assert sid_info == {7: {"channel": "orderbook_delta", "tickers": []}}
    assert pilot._handle_control_frame({"type": "ok", "id": 1}, sid_info, acks, errors)
    assert pilot._handle_control_frame(
        {"type": "error", "id": 2, "msg": {"code": 6, "msg": "bad channel"}},
        sid_info,
        acks,
        errors,
    )
    assert len(errors) == 1 and errors[0]["code"] == "6"
    assert pilot._handle_control_frame({"type": "unsubscribed", "sid": 7}, sid_info, acks, errors)
    assert sid_info == {}
    assert not pilot._handle_control_frame({"type": "orderbook_delta", "msg": {}}, sid_info, acks, errors)
    assert dict(acks) == {"subscribed": 1, "ok": 1, "error": 1, "unsubscribed": 1}


def test_sanitize_frame_shape_omits_values() -> None:
    frame = {
        "type": "orderbook_snapshot",
        "sid": 1,
        "seq": 2,
        "msg": {
            "market_ticker": "SECRET_OR_VALUE_NOT_EMITTED",
            "yes_dollars_fp": [["0.5000", "10.00"]],
            "no_dollars_fp": [],
        },
    }
    shape = pilot.sanitize_frame_shape(frame)
    dumped = str(shape)
    assert "SECRET_OR_VALUE_NOT_EMITTED" not in dumped
    assert "0.5000" not in dumped
    assert shape["msg_shape"]["yes_dollars_fp"] == "list(1):list[str,str]"
    assert shape["msg_shape"]["no_dollars_fp"] == "list(0):empty"
    assert shape["msg_shape"]["market_ticker"] == "str"


def test_fillability_samples_and_dir_bytes(tmp_path: Path) -> None:
    proc = BookStreamProcessor()
    t0 = datetime(2026, 12, 31, 6, 0, 0, tzinfo=UTC)
    ticker = "KXBTC15M-26DEC310130-30"
    proc.process_frame(
        {
            "type": "orderbook_snapshot",
            "sid": 1,
            "seq": 1,
            "msg": {
                "market_ticker": ticker,
                "yes_dollars": [["0.4800", "20"]],
                "no_dollars": [["0.5000", "6"], ["0.4900", "10"]],
            },
        },
        received_utc=t0,
    )
    t1 = t0 + timedelta(seconds=20)
    proc.process_frame(
        {
            "type": "orderbook_delta",
            "sid": 1,
            "seq": 2,
            "msg": {
                "market_ticker": ticker,
                "side": "no",
                "price_dollars": "0.5000",
                "delta_fp": "-2",
            },
        },
        received_utc=t1,
    )
    samples = pilot._fillability_samples(proc, {ticker: t0}, {ticker: t1})[ticker]
    labels = {row["label"] for row in samples}
    assert {"+1s", "+15s", "last_ts"} <= labels
    yes_10_t1 = next(r for r in samples if r["label"] == "+1s" and r["side"] == "YES" and r["qty"] == 10)
    assert yes_10_t1["fillable"] is True
    assert yes_10_t1["vwap_dollars"] == pytest.approx(0.504)
    yes_10_last = next(r for r in samples if r["label"] == "last_ts" and r["side"] == "YES" and r["qty"] == 10)
    assert yes_10_last["fillable"] is True
    assert yes_10_last["vwap_dollars"] == pytest.approx(0.506)

    (tmp_path / "a.txt").write_bytes(b"12345")
    assert pilot._dir_regular_bytes(tmp_path) == 5


def test_live_ws_v2_dollars_fp_snapshot_and_ms_timestamps() -> None:
    proc = BookStreamProcessor()
    t0 = datetime(2026, 12, 31, 6, 24, 41, tzinfo=UTC)
    ticker = "KXBTC15M-26DEC310130-30"

    snap_ev = proc.process_frame(
        {
            "type": "orderbook_snapshot",
            "sid": 1,
            "seq": 1,
            "sending_ts_ms": 1798698281039,
            "msg": {
                "market_ticker": ticker,
                "market_id": "01a2c8c1-d439-70a8-984a-ee0667316341",
                "clock": 47167193385,
                "yes_dollars_fp": [["0.0100", "2694.05"], ["0.0110", "6284.02"]],
                "no_dollars_fp": [["0.9870", "1477.67"], ["0.9880", "765.87"]],
            },
        },
        received_utc=t0,
    )
    assert snap_ev["event_kind"] == "orderbook_snapshot"
    assert snap_ev["baseline_established"] is True
    assert snap_ev["source_ts_utc"] == "2026-12-31T06:24:41.039000+00:00"
    assert snap_ev["detail"]["yes_levels"] == 2
    assert snap_ev["detail"]["no_levels"] == 2

    delta_ev = proc.process_frame(
        {
            "type": "orderbook_delta",
            "sid": 1,
            "seq": 2,
            "sending_ts_ms": 1798698281053,
            "msg": {
                "market_ticker": ticker,
                "side": "no",
                "price_dollars": "0.9880",
                "delta_fp": "-40.00",
                "ts": "2026-12-31T06:24:41.053Z",
                "ts_ms": 1798698281053,
            },
        },
        received_utc=t0 + timedelta(milliseconds=20),
    )
    assert delta_ev["event_kind"] == "orderbook_delta"
    assert delta_ev["detail"]["resulting_size"] == "725.87"
    assert delta_ev["source_ts_utc"] == "2026-12-31T06:24:41.053000+00:00"

    fill = proc.estimate_fill(ticker, "YES", 10, at_ts=t0 + timedelta(milliseconds=20))
    assert fill["fillable"] is True
    assert fill["vwap_dollars"] == pytest.approx(0.012)

    tick_ev = proc.process_frame(
        {
            "type": "ticker",
            "sid": 2,
            "sending_ts_ms": 1798698286793,
            "msg": {
                "market_ticker": ticker,
                "price_dollars": "0.0190",
                "yes_bid_dollars": "0.0190",
                "yes_ask_dollars": "0.0200",
                "yes_bid_size_fp": "3118.25",
                "yes_ask_size_fp": "6319.89",
                "last_trade_size_fp": "27.74",
                "volume_fp": "6568999.86",
                "open_interest_fp": "2344130.08",
                "dollar_volume": 3284499,
                "dollar_open_interest": 1172065,
                "ts": 1798698286,
                "ts_ms": 1798698286688,
                "time": "2026-12-31T06:24:46.688Z",
            },
        },
        received_utc=t0 + timedelta(seconds=5),
    )
    assert tick_ev["event_kind"] == "ticker"
    assert tick_ev["source_ts_utc"] == "2026-12-31T06:24:46.688000+00:00"
    assert tick_ev["detail"]["price_dollars"] == "0.0190"
    assert tick_ev["detail"]["yes_bid_size_fp"] == "3118.25"
    assert tick_ev["detail"]["dollar_volume"] == 3284499

    # Reject snapshots with no recognized level arrays or conflicting representations.
    proc2 = BookStreamProcessor()
    missing_ev = proc2.process_frame(
        {"type": "orderbook_snapshot", "sid": 1, "seq": 1, "msg": {"market_ticker": ticker}},
        received_utc=t0,
    )
    assert missing_ev["event_kind"] == "rejected_frame"
    assert missing_ev["reason"] == "missing_snapshot_levels"

    # Reject unknown future level renames even when market_id + clock are present.
    rename_ev = proc2.process_frame(
        {
            "type": "orderbook_snapshot",
            "sid": 3,
            "seq": 1,
            "msg": {
                "market_ticker": ticker,
                "market_id": "01a2c8c1-d439-70a8-984a-ee0667316341",
                "clock": 123,
                "yes_bids": [["0.5000", "1.00"]],
            },
        },
        received_utc=t0,
    )
    assert rename_ev["event_kind"] == "rejected_frame"
    assert rename_ev["reason"] == "missing_snapshot_levels"

    # Accept genuinely empty live WS v2 snapshot (omitted arrays, carries market_id + clock).
    empty_live_ev = proc2.process_frame(
        {
            "type": "orderbook_snapshot",
            "sid": 4,
            "seq": 1,
            "msg": {
                "market_ticker": ticker,
                "market_id": "01a2c8c1-d439-70a8-984a-ee0667316341",
                "clock": 456,
            },
        },
        received_utc=t0,
    )
    assert empty_live_ev["event_kind"] == "orderbook_snapshot"
    assert empty_live_ev["baseline_established"] is True
    assert empty_live_ev["detail"]["yes_levels"] == 0
    assert empty_live_ev["detail"]["no_levels"] == 0

    conflict_ev = proc2.process_frame(
        {
            "type": "orderbook_snapshot",
            "sid": 2,
            "seq": 1,
            "msg": {
                "market_ticker": ticker,
                "yes_dollars_fp": [["0.5000", "10.00"]],
                "no_dollars_fp": [],
                "yes_dollars": [["0.5100", "10.00"]],
                "no_dollars": [],
            },
        },
        received_utc=t0,
    )
    assert conflict_ev["event_kind"] == "rejected_frame"
    assert conflict_ev["reason"] == "conflicting_snapshot_units"


def test_spool_append_records_batch_and_tail_recovery(tmp_path: Path) -> None:
    from kxbtc15m_spool import (
        SpoolPausedError,
        _tail_max_sequence,
        append_records_batch,
        close_active_segment,
        iter_records,
        verify_spool,
    )

    spool_dir = tmp_path.resolve() / "spool"
    t0 = datetime(2026, 12, 31, 6, 0, 0, tzinfo=UTC)
    items = [
        ({"kind": "evt", "i": i, "approved_for_execution": False}, t0 + timedelta(seconds=i))
        for i in range(10)
    ]
    envs = append_records_batch(
        spool_dir,
        items,
        min_free_bytes=0,
        max_segment_bytes=900,
    )
    assert [e["sequence"] for e in envs] == list(range(1, 11))
    assert close_active_segment(spool_dir) is not None
    ver = verify_spool(spool_dir)
    assert ver["ok"] is True
    assert ver["closed_segments"] >= 2
    recs = list(iter_records(spool_dir))
    assert [r["sequence"] for r in recs] == list(range(1, 11))

    # _tail_max_sequence handles closed segment without full parse
    seg_files = sorted(spool_dir.rglob("*.jsonl"))
    assert _tail_max_sequence(seg_files[-1]) == 10

    # Backpressure mid-batch preserves committed prefix and raises SpoolPausedError
    spool_bp = tmp_path.resolve() / "spool_bp"
    with pytest.raises(SpoolPausedError) as exc_info:
        append_records_batch(
            spool_bp,
            items,
            min_free_bytes=0,
            max_segment_bytes=500,
            max_pending_segments=1,
        )
    assert exc_info.value.state == "paused_backpressure"
    bp_recs = list(iter_records(spool_bp))
    assert len(bp_recs) >= 1
    assert [r["sequence"] for r in bp_recs] == list(range(1, len(bp_recs) + 1))

    # Pre-validation rejects oversized record before touching disk/rotating segments
    from kxbtc15m_spool import MAX_RECORD_BYTES

    spool_big = tmp_path.resolve() / "spool_big"
    with pytest.raises(ValueError, match="record_too_large"):
        append_records_batch(
            spool_big,
            [
                ({"kind": "ok", "approved_for_execution": False}, t0),
                ({"kind": "big", "blob": "x" * MAX_RECORD_BYTES, "approved_for_execution": False}, t0),
            ],
            min_free_bytes=0,
        )
    assert not (spool_big / "segments").exists()

    # Tuple approved_for_execution bypass rejected
    with pytest.raises(ValueError, match="execution_denied"):
        append_records_batch(
            spool_big,
            [({"nested": ({"approved_for_execution": True},)}, t0)],
            min_free_bytes=0,
        )


def test_review_fixes_recorder_sign_path_and_pilot_helpers() -> None:
    # _sign_path boundary, fragment, and traversal checks
    with patch("kalshi_client._load_env"):
        client = KalshiClient(KalshiClientConfig())
    assert client._sign_path("/trade-api/ws/v2#frag") == "/trade-api/ws/v2"
    assert client._sign_path("/trade-api/v20/foo") == "/trade-api/v2/trade-api/v20/foo"
    with pytest.raises(ValueError, match="invalid_sign_path"):
        client._sign_path("/trade-api/../secret")

    # Partial side rename rejected even when the other side is valid
    proc = BookStreamProcessor()
    t0 = datetime(2026, 12, 31, 6, 30, 0, tzinfo=UTC)
    ticker = "KXBTC15M-26DEC310145-45"
    ev = proc.process_frame(
        {
            "type": "orderbook_snapshot",
            "sid": 1,
            "seq": 1,
            "msg": {
                "market_ticker": ticker,
                "yes_dollars_fp": [["0.5000", "10.00"]],
                "no_dollars_fp_v2": [["0.4900", "10.00"]],
            },
        },
        received_utc=t0,
    )
    assert ev["event_kind"] == "rejected_frame"
    assert ev["reason"] == "missing_snapshot_levels"

    # Negative epoch ts_ms falls back cleanly to valid ISO time
    ev_ts = proc.process_frame(
        {
            "type": "ticker",
            "sid": 2,
            "seq": 7,
            "msg": {
                "market_ticker": ticker,
                "ts_ms": -5,
                "time": "2026-12-31T06:30:05.123Z",
                "price_dollars": "NaN",
            },
        },
        received_utc=t0,
    )
    assert ev_ts["source_ts_utc"] == "2026-12-31T06:30:05.123000+00:00"
    assert ev_ts["detail"]["price_dollars"] is None
    assert ev_ts["sid"] == 2 and ev_ts["seq"] == 7

    # reset_sid allows reused sid to accept fresh seq=1 snapshot
    proc.process_frame(
        {
            "type": "orderbook_snapshot",
            "sid": 10,
            "seq": 50,
            "msg": {"market_ticker": ticker, "yes_dollars_fp": [["0.5000", "1.00"]], "no_dollars_fp": []},
        },
        received_utc=t0 + timedelta(seconds=1),
    )
    proc.reset_sid(10)
    reused = proc.process_frame(
        {
            "type": "orderbook_snapshot",
            "sid": 10,
            "seq": 1,
            "msg": {"market_ticker": ticker, "yes_dollars_fp": [["0.5100", "2.00"]], "no_dollars_fp": []},
        },
        received_utc=t0 + timedelta(seconds=2),
    )
    assert reused["event_kind"] == "orderbook_snapshot"
    assert reused["baseline_established"] is True

    # Sibling tickers preserved on resubscribe & >48-char shape key preserves type
    seq = iter([1, 2])
    cmds = pilot.build_resubscribe_commands(
        lambda: next(seq),
        sid=10,
        ticker="KXBTC15M-A",
        tickers_for_sid=["KXBTC15M-A", "KXBTC15M-B"],
    )
    assert cmds[1]["params"]["market_tickers"] == ["KXBTC15M-A", "KXBTC15M-B"]
    long_key = "k" * 60
    shape = pilot.sanitize_frame_shape({"type": "ticker", "msg": {long_key: 123}})
    assert shape["msg_shape"][long_key[:48]] == "int"
    assert "[REDACTED]" in pilot._redact_text("bad KALSHI-ACCESS-SIGNATURE: abcdef")



