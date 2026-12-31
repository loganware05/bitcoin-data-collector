"""Tests for Issue #92: gzip-6 spool segments, 1s ring buffer, and sustained WS v2 collector."""

from __future__ import annotations

import gzip
import importlib.util
import json
from datetime import UTC, datetime, timedelta
from pathlib import Path

import pytest

import kxbtc15m_spool as spool
from kxbtc15m_ws_recorder import BookStreamProcessor

_COLLECTOR_PATH = Path(__file__).resolve().parents[1] / "scripts" / "verdant" / "btc15_ws_collector.py"
_SPEC = importlib.util.spec_from_file_location("btc15_ws_collector", _COLLECTOR_PATH)
assert _SPEC and _SPEC.loader
collector = importlib.util.module_from_spec(_SPEC)
_SPEC.loader.exec_module(collector)


def test_gzip_spool_compress_verify_iter_archive(tmp_path: Path) -> None:
    spool_dir = tmp_path.resolve() / "spool"
    archive_dir = tmp_path.resolve() / "archive"
    archive_dir.mkdir(parents=True)
    t0 = datetime(2026, 12, 31, 7, 0, 0, tzinfo=UTC)

    items = [
        (
            {
                "kind": "orderbook_delta",
                "padding": "A" * 400,
                "i": i,
                "approved_for_execution": False,
            },
            t0 + timedelta(seconds=i),
        )
        for i in range(12)
    ]
    envs = spool.append_records_batch(
        spool_dir,
        items,
        min_free_bytes=0,
        max_segment_bytes=1600,
        compress_closed=True,
    )
    assert [e["sequence"] for e in envs] == list(range(1, 13))
    man = spool.close_active_segment(spool_dir, compress_closed=True)
    assert man is not None
    assert man["compression"] == "gzip"
    assert man["byte_count"] < man["uncompressed_byte_count"]
    assert man["sha256"] != man["uncompressed_sha256"]

    # No leftover .active files; only .jsonl.gz + manifest
    assert list(spool_dir.rglob("*.active")) == []
    gz_files = sorted(spool_dir.rglob("*.jsonl.gz"))
    assert len(gz_files) >= 2

    # verify_spool + iter_records + archive_closed_segments
    ver = spool.verify_spool(spool_dir)
    assert ver["ok"] is True
    assert ver["closed_segments"] == len(gz_files)
    recs = list(spool.iter_records(spool_dir))
    assert [r["sequence"] for r in recs] == list(range(1, 13))
    assert recs[0]["payload"]["i"] == 0
    assert recs[-1]["payload"]["i"] == 11

    arch = spool.archive_closed_segments(spool_dir, archive_dir)
    assert arch["state"] == "ok"
    assert arch["archived_now"] == len(gz_files)
    ver_arch = spool.verify_spool(spool_dir, archive_root=archive_dir)
    assert ver_arch["ok"] is True
    assert ver_arch["verified_archive"] == len(gz_files)

    # _tail_max_sequence handles closed .jsonl.gz directly
    assert spool._tail_max_sequence(gz_files[-1]) == 12


def test_gzip_spool_detects_tamper_and_bomb_cap(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    spool_dir = tmp_path.resolve() / "spool"
    t0 = datetime(2026, 12, 31, 7, 0, 0, tzinfo=UTC)
    spool.append_record(
        spool_dir,
        {"kind": "evt", "pad": "Z" * 500, "approved_for_execution": False},
        recorded_at=t0,
        min_free_bytes=0,
        compress_closed=True,
    )
    spool.close_active_segment(spool_dir, compress_closed=True)
    gz_file = next(spool_dir.rglob("*.jsonl.gz"))
    man_file = spool._manifest_path(gz_file)

    # Bomb cap enforced
    monkeypatch.setattr(spool, "MAX_DECOMPRESSED_SEGMENT_BYTES", 64)
    ver_bomb = spool.verify_spool(spool_dir)
    assert ver_bomb["ok"] is False
    assert any("decompressed_segment_too_large" in e for e in ver_bomb["errors"])
    with pytest.raises(ValueError, match="decompressed_segment_too_large"):
        list(spool.iter_records(spool_dir))
    monkeypatch.undo()

    # Tampered uncompressed_sha256 rejected
    man = json.loads(man_file.read_text())
    man["uncompressed_sha256"] = "0" * 64
    man_file.write_text(json.dumps(man))
    ver_bad_raw = spool.verify_spool(spool_dir)
    assert ver_bad_raw["ok"] is False
    assert any("local_uncompressed_hash_mismatch" in e for e in ver_bad_raw["errors"])

    # Corrupt gzip bytes rejected
    gz_file.write_bytes(gzip.compress(b"corrupt")[:5])
    with pytest.raises(ValueError):
        spool._sha256_gzip_uncompressed(gz_file)


def test_mixed_plain_and_gzip_segments_iterate_in_order(tmp_path: Path) -> None:
    spool_dir = tmp_path.resolve() / "spool"
    t0 = datetime(2026, 12, 31, 7, 0, 0, tzinfo=UTC)
    spool.append_record(
        spool_dir,
        {"kind": "plain", "approved_for_execution": False},
        recorded_at=t0,
        min_free_bytes=0,
        compress_closed=False,
    )
    spool.close_active_segment(spool_dir, compress_closed=False)
    spool.append_record(
        spool_dir,
        {"kind": "gz", "approved_for_execution": False},
        recorded_at=t0 + timedelta(seconds=10),
        min_free_bytes=0,
        compress_closed=True,
    )
    spool.close_active_segment(spool_dir, compress_closed=True)
    assert spool.verify_spool(spool_dir)["ok"] is True
    recs = list(spool.iter_records(spool_dir))
    assert [r["payload"]["kind"] for r in recs] == ["plain", "gz"]
    assert [r["sequence"] for r in recs] == [1, 2]


def test_1s_downsampled_ring_buffer_causality_and_invalidation() -> None:
    proc = BookStreamProcessor(max_history_per_ticker=10, max_1s_history_per_ticker=60)
    ticker = "KXBTC15M-26DEC310200-00"
    t0 = datetime(2026, 12, 31, 7, 0, 0, tzinfo=UTC)

    proc.process_frame(
        {
            "type": "orderbook_snapshot",
            "sid": 1,
            "seq": 1,
            "msg": {
                "market_ticker": ticker,
                "yes_dollars_fp": [["0.4800", "100.00"]],
                "no_dollars_fp": [["0.5000", "100.00"]],
            },
        },
        received_utc=t0,
    )
    # Emit 200 deltas over 20 seconds (10/s) — far beyond exact buffer of 10!
    seq = 1
    for sec in range(20):
        for sub in range(10):
            seq += 1
            ts = t0 + timedelta(seconds=sec, milliseconds=sub * 50)
            proc.process_frame(
                {
                    "type": "orderbook_delta",
                    "sid": 1,
                    "seq": seq,
                    "msg": {
                        "market_ticker": ticker,
                        "side": "no",
                        "price_dollars": "0.5000",
                        "delta_fp": "1.00",
                    },
                },
                received_utc=ts,
            )

    # Query +2s and +10s: rolled off exact buffer, served causally from 1s ring buffer!
    st_2s = proc.book_at_or_before(ticker, t0 + timedelta(seconds=2, milliseconds=400))
    assert st_2s is not None
    assert datetime.fromisoformat(st_2s["received_utc"]) <= t0 + timedelta(seconds=2, milliseconds=400)
    # First entry in second 2 must NOT leak later deltas from second 2 (sub=9)!
    assert datetime.fromisoformat(st_2s["received_utc"]) == t0 + timedelta(seconds=2)

    fill_10s = proc.estimate_fill(ticker, "YES", 5, at_ts=t0 + timedelta(seconds=10, milliseconds=500))
    assert fill_10s["fillable"] is True
    assert fill_10s["vwap_dollars"] == pytest.approx(0.5)

    # Trigger a sequence gap at t0 + 25s, then roll exact buffer past it with a new snapshot.
    gap_ts = t0 + timedelta(seconds=25)
    proc.process_frame(
        {
            "type": "orderbook_delta",
            "sid": 1,
            "seq": seq + 99,
            "msg": {
                "market_ticker": ticker,
                "side": "no",
                "price_dollars": "0.5000",
                "delta_fp": "1.00",
            },
        },
        received_utc=gap_ts,
    )
    snap2_ts = t0 + timedelta(seconds=30)
    proc.process_frame(
        {
            "type": "orderbook_snapshot",
            "sid": 1,
            "seq": seq + 200,
            "msg": {
                "market_ticker": ticker,
                "yes_dollars_fp": [["0.4900", "50.00"]],
                "no_dollars_fp": [["0.4900", "50.00"]],
            },
        },
        received_utc=snap2_ts,
    )
    # Fill exact buffer with post-recovery deltas so gap_ts rolls off exact history.
    cur_seq = seq + 200
    for i in range(15):
        cur_seq += 1
        proc.process_frame(
            {
                "type": "orderbook_delta",
                "sid": 1,
                "seq": cur_seq,
                "msg": {
                    "market_ticker": ticker,
                    "side": "no",
                    "price_dollars": "0.4900",
                    "delta_fp": "1.00",
                },
            },
            received_utc=snap2_ts + timedelta(milliseconds=100 * (i + 1)),
        )

    # Gap window (t0 + 26s) MUST still report broken baseline (None), never masked!
    assert proc.book_at_or_before(ticker, t0 + timedelta(seconds=26)) is None
    assert proc.estimate_fill(ticker, "YES", 1, at_ts=t0 + timedelta(seconds=26))["reason"] == "no_continuous_baseline"
    # Pre-gap (+10s) and post-recovery (+30.5s) remain readable!
    assert proc.book_at_or_before(ticker, t0 + timedelta(seconds=10, milliseconds=500)) is not None
    assert proc.book_at_or_before(ticker, snap2_ts + timedelta(milliseconds=500)) is not None


def test_collector_helpers() -> None:
    assert collector.next_backoff_s(1.0) == 2.0
    assert collector.next_backoff_s(2.0) == 4.0
    assert collector.next_backoff_s(45.0) == 60.0
    assert collector.next_backoff_s(60.0) == 60.0

    to_add, to_remove = collector.diff_tickers(
        {"KXBTC15M-A", "KXBTC15M-B"},
        {"KXBTC15M-B", "KXBTC15M-C"},
    )
    assert to_add == ["KXBTC15M-C"]
    assert to_remove == ["KXBTC15M-A"]

    sid_info = {
        1: {"channel": "orderbook_delta", "tickers": ["KXBTC15M-A", "KXBTC15M-B"]},
        2: {"channel": "ticker", "tickers": ["KXBTC15M-C"]},
    }
    assert collector._sids_for_tickers(sid_info, {"KXBTC15M-A"}) == [1]
    assert collector._sids_for_tickers(sid_info, {"KXBTC15M-C"}) == [2]


def test_partial_close_crash_recovery_drain_cap_and_evict(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    # 1. Partial-close crash: .active left behind after .gz + manifest were durable
    spool_dir = tmp_path.resolve() / "spool_crash"
    t0 = datetime(2026, 12, 31, 7, 0, 0, tzinfo=UTC)
    spool.append_record(
        spool_dir,
        {"kind": "evt", "approved_for_execution": False},
        recorded_at=t0,
        min_free_bytes=0,
        compress_closed=True,
    )
    act_before = next(spool_dir.rglob("*.active"))
    act_bytes = act_before.read_bytes()
    spool.close_active_segment(spool_dir, compress_closed=True)
    # Simulate crash leaving .active alongside .gz + manifest
    act_before.write_bytes(act_bytes)
    act_before.chmod(0o600)
    spool.append_record(
        spool_dir,
        {"kind": "evt2", "approved_for_execution": False},
        recorded_at=t0 + timedelta(seconds=1),
        min_free_bytes=0,
        compress_closed=True,
    )
    assert not act_before.exists()
    spool.close_active_segment(spool_dir, compress_closed=True)
    assert spool.verify_spool(spool_dir)["ok"] is True
    assert [r["sequence"] for r in spool.iter_records(spool_dir)] == [1, 2]

    # 2. Partial-close crash: .active + .gz with missing manifest -> rebuilt and cleaned
    spool_noman = tmp_path.resolve() / "spool_noman"
    spool.append_record(
        spool_noman,
        {"kind": "evt", "approved_for_execution": False},
        recorded_at=t0,
        min_free_bytes=0,
        compress_closed=True,
    )
    act2 = next(spool_noman.rglob("*.active"))
    act2_bytes = act2.read_bytes()
    spool.close_active_segment(spool_noman, compress_closed=True)
    gz2 = next(spool_noman.rglob("*.jsonl.gz"))
    spool._manifest_path(gz2).unlink()
    act2.write_bytes(act2_bytes)
    act2.chmod(0o600)
    spool.append_record(
        spool_noman,
        {"kind": "evt2", "approved_for_execution": False},
        recorded_at=t0 + timedelta(seconds=1),
        min_free_bytes=0,
        compress_closed=True,
    )
    assert not act2.exists()
    assert spool._manifest_path(gz2).is_file()
    spool.close_active_segment(spool_noman, compress_closed=True)
    assert spool.verify_spool(spool_noman)["ok"] is True

    # 3. _drain_to_newline enforces gzip byte budget
    import io

    big_line = io.BytesIO(b"x" * 200)
    with pytest.raises(ValueError, match="decompressed_segment_too_large"):
        spool._drain_to_newline(big_line, remaining_bytes=50, seg_name="bomb.jsonl.gz")

    # 4. max_segment_bytes > MAX_DECOMPRESSED_SEGMENT_BYTES rejected when compress_closed=True
    with pytest.raises(ValueError, match="max_segment_bytes_exceeds_decompressed_cap"):
        spool.append_record(
            spool_dir,
            {"kind": "x", "approved_for_execution": False},
            recorded_at=t0 + timedelta(seconds=5),
            min_free_bytes=0,
            max_segment_bytes=spool.MAX_DECOMPRESSED_SEGMENT_BYTES + 1,
            compress_closed=True,
        )

    # 5. _tail_max_sequence fails closed on corrupt unmanifested .gz
    corrupt_gz = spool_noman / "segments" / "2026" / "12" / "31" / "07" / "seg_20261231T07_000000000099.jsonl.gz"
    corrupt_gz.write_bytes(b"not-gzip")
    corrupt_gz.chmod(0o600)
    with pytest.raises(ValueError, match="corrupt_gzip_segment"):
        spool._tail_max_sequence(corrupt_gz)

    # 6. verify_spool handles unreadable segment without aborting
    monkeypatch.setattr(spool, "MAX_DECOMPRESSED_SEGMENT_BYTES", 128 * 1024 * 1024)
    ver = spool.verify_spool(spool_noman)
    assert ver["ok"] is False

    # 7. evict_ticker removes book, exact history, and 1s history
    proc = BookStreamProcessor()
    ticker = "KXBTC15M-26DEC310200-00"
    proc.process_frame(
        {
            "type": "orderbook_snapshot",
            "sid": 1,
            "seq": 1,
            "msg": {"market_ticker": ticker, "yes_dollars_fp": [["0.5000", "10.00"]], "no_dollars_fp": []},
        },
        received_utc=t0,
    )
    assert proc.book_at_or_before(ticker, t0) is not None
    proc.evict_ticker(ticker)
    assert proc.book_at_or_before(ticker, t0) is None
    assert ticker not in proc._history and ticker not in proc._history_1s and 1 not in proc._books


def test_build_rotation_commands_unsubscribes_before_resubscribing() -> None:
    seq = iter([10, 11, 12, 13])
    sid_info = {
        1: {"channel": "orderbook_delta", "tickers": ["KXBTC15M-OLD", "KXBTC15M-KEEP"]},
        2: {"channel": "ticker", "tickers": ["KXBTC15M-OLD"]},
    }
    cmds, pending = collector.build_rotation_commands(
        lambda: next(seq),
        channels=["orderbook_delta", "ticker"],
        sid_info=sid_info,
        to_add=["KXBTC15M-NEW"],
        to_remove=["KXBTC15M-OLD"],
        found={"KXBTC15M-KEEP", "KXBTC15M-NEW"},
    )
    # Must unsubscribe stale sids FIRST so Kalshi doesn't drop newly added tickers.
    assert cmds[0] == {"id": 10, "cmd": "unsubscribe", "params": {"sids": [1, 2]}}
    assert cmds[1] == {
        "id": 11,
        "cmd": "subscribe",
        "params": {
            "channels": ["orderbook_delta", "ticker"],
            "market_tickers": ["KXBTC15M-KEEP", "KXBTC15M-NEW"],
        },
    }
    assert len(cmds) == 2
    assert pending == {11: ["KXBTC15M-KEEP", "KXBTC15M-NEW"]}

    # Pure addition (no removals) sends only subscribe.
    seq2 = iter([20])
    cmds2, pending2 = collector.build_rotation_commands(
        lambda: next(seq2),
        channels=["orderbook_delta", "ticker"],
        sid_info={1: {"channel": "orderbook_delta", "tickers": ["KXBTC15M-KEEP"]}},
        to_add=["KXBTC15M-NEW"],
        to_remove=[],
        found={"KXBTC15M-KEEP", "KXBTC15M-NEW"},
    )
    assert len(cmds2) == 1
    assert cmds2[0]["cmd"] == "subscribe"
    assert pending2 == {20: ["KXBTC15M-NEW"]}


