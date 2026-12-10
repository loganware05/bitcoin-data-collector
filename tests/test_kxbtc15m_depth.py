from datetime import UTC, datetime, timedelta
import pytest
from kxbtc15m_depth import atomic_json, normalize, fill_price
from kxbtc15m_depth_health import health


def test_dollar_book_and_liquidity():
    b = normalize(
        {
            "orderbook_fp": {
                "yes_dollars": [["0.40", "1.5"], ["0.39", "4"]],
                "no_dollars": [["0.59", "3"]],
            }
        }
    )
    assert b["yes_asks"] == [[0.41, 3]]
    assert fill_price(b["yes_asks"]) is None
    assert fill_price(b["no_asks"]) == 0.607
    with pytest.raises(ValueError):
        normalize({"yes": [[60, 2]], "no": [[50, 2]]})


def test_atomic_failure_and_reconciliation(tmp_path):
    a, b = tmp_path / "mounted", tmp_path / "staged"
    op = datetime(2025, 1, 1, tzinfo=UTC)
    name = "kxbtc15m_tick_20250101T000000Z.json"
    row = dict(
        open_time_utc=op.isoformat(),
        close_time_utc=(op + timedelta(minutes=15)).isoformat(),
        book_received=op.isoformat(),
        index_received=op.isoformat(),
        settlement_index_source="cf_benchmarks",
        settlement_index=61000,
        raw_book={"yes": []},
        skew_s=0,
        levels={"yes_bids": [[0.5, 4]]},
    )
    path = a / "depth_v1" / name
    for root in [a, b]:
        atomic_json(root / "depth_v1" / name, {"samples": [row]})
    with pytest.raises(TypeError):
        atomic_json(path, object())
    assert health([a, b], op)["paired"] == 1
    row["skew_s"] = 6
    atomic_json(path, {"samples": [row]})
    assert health([a], op)["observed"] == 0
    assert len(health([a, b], op)["quarantined"]) == 1
    path.write_bytes(b"")
    assert len(health([a], op)["missing_completed"]) == 192


def test_missing_time_is_unknown_and_stale_index_is_excluded(tmp_path):
    op = datetime(2025, 1, 1, tzinfo=UTC)
    p = tmp_path / "depth_v1" / "kxbtc15m_tick_20250101T000000Z.json"
    row = dict(
        open_time_utc=op.isoformat(),
        close_time_utc=(op + timedelta(minutes=15)).isoformat(),
        book_received=op.isoformat(),
        index_received=op.isoformat(),
        settlement_index_source="cf_benchmarks",
        settlement_index=1,
        raw_book={"orderbook_fp": {}},
        levels={},
        skew_s=0.5,
    )
    atomic_json(p, {"samples": [row]})
    h = health([tmp_path], op)
    assert h["paired"] == 1 and h["bilateral"] == 0
    row["index_source_time"] = int((op.timestamp() - 35) * 1000)
    atomic_json(p, {"samples": [row]})
    assert health([tmp_path], op)["paired"] == 0
