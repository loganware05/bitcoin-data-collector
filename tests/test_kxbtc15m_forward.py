import json
import sys
from pathlib import Path

import pandas as pd
import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts/research"))
import kxbtc15m_forward as forward

START = pd.Timestamp("2025-12-02T10:00:00Z")
END = START + pd.Timedelta(days=7)


def row(opened, sec=1):
    return dict(
        timestamp=(opened + pd.Timedelta(seconds=sec)).isoformat(),
        open_time_utc=opened.isoformat(),
        close_time_utc=(opened + forward.STEP).isoformat(),
        contract_ticker=str(opened),
        counts_as_edge_evidence=True,
        settlement_index_source="cf_benchmarks",
        settlement_index=60100,
        target_price=60090,
        yes_ask=0.52,
        yes_bid=0.50,
        no_bid=0.48,
        no_ask=0.5,
        model_probability_up=0.55,
        recommendation="BUY YES",
        fee_per_contract=0.02,
    )


def test_exact_window_boundaries_and_duplicates():
    frame = forward.normalize(
        [
            row(START - forward.STEP),
            row(START),
            row(START),
            row(END - forward.STEP, 899),
            row(END - forward.STEP, 900),
            row(END),
            row(START + pd.Timedelta(minutes=1)),
        ],
        START,
        END,
    )
    assert frame.open.tolist() == [START, END - forward.STEP]


def test_future_outcome_and_later_tick_cannot_change_trailing_signal():
    samples = [row(START, s) for s in (1, 18, 35, 52, 69)]
    frame = forward.normalize(samples, START, END)
    before = forward.verified_features(frame)
    frame.loc[frame.index[-1], "settlement_index"] += 500
    after = forward.verified_features(frame)
    pd.testing.assert_series_equal(before.v30.iloc[:-1], after.v30.iloc[:-1])
    assert forward.label_status(frame, {"rows": []})["missing_contracts"] == 1


def test_offline_bundle_without_any_ticks(tmp_path):
    config = json.loads(forward.CONFIG.read_text())
    config.update(start=str(START), end_exclusive=str(END))
    forward.evaluate(config, [tmp_path], tmp_path, tmp_path / "absent", tmp_path)
    result = json.loads((tmp_path / "results.json").read_text())
    assert result["strategies"]["velocity_base"]["missing"] == 672
    assert result["strategies"]["distance_base"]["upper"] == 1
    assert "settlement" not in result


def test_preclose_guard_and_code_lock(tmp_path):
    cfg = json.loads(forward.CONFIG.read_text())
    future = pd.Timestamp.now(tz="UTC") + pd.Timedelta(days=2)
    cfg.update(start=str(future), end_exclusive=str(future + pd.Timedelta(days=7)))
    with pytest.raises(ValueError, match="still open"):
        forward.evaluate(cfg, [tmp_path], tmp_path, tmp_path, tmp_path)
    cfg.update(
        start=str(START),
        end_exclusive=str(END),
        source_sha256={"kxbtc15m_replay.py": "wrong"},
    )
    with pytest.raises(ValueError, match="Changed frozen"):
        forward.evaluate(cfg, [tmp_path], tmp_path, tmp_path, tmp_path)


def test_rule_outputs_match_locked_replay():
    frame = forward.verified_features(
        forward.normalize([row(START, s) for s in [1, 18, 35]], START, END)
    )
    result = forward.frozen.performance([frame], 672, "distance")
    assert result["states"] == {"missed_exit": 1}
    assert result["hits"] == 0 and result["missing"] == 671
