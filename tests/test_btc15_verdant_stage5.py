"""Offline tests for BTC15 Verdant pipeline Stage 5 (#88).

Covers versioned context envelope, completed-bar & causal availability filtering,
forbidden leakage column exclusion, empty/constant column unavailability,
UTC-boundary scheduling without stacking, separate BTC15 outcome join (excluding
legacy/conflicting/future/post-close), purged time-and-contract splits with
embargo, train-only transform fitting, and reduced-feed benchmarking.
"""

from __future__ import annotations

import json
import subprocess
import sys
from datetime import UTC, datetime, timedelta
from pathlib import Path

import pytest

from kxbtc15m_context_feed import (
    CONTEXT_FEED_SCHEMA,
    benchmark_reduced_feeds,
    build_context_snapshot,
    evaluate_utc_schedule,
    fit_transform_train_only,
    is_forbidden_feature,
    join_btc15_outcomes,
    purged_time_contract_split,
)

REPO_ROOT = Path(__file__).resolve().parents[1]
CLI_SCRIPT = REPO_ROOT / "scripts" / "verdant" / "btc15_context_check.py"
T0 = datetime(2026, 12, 30, 12, 0, 0, tzinfo=UTC)


def test_utc_schedule_alignment_and_no_stacking():
    r1 = evaluate_utc_schedule(T0 + timedelta(minutes=7), 900)
    assert r1["run"] is True and r1["slot_utc"] == T0.isoformat()

    # In-flight job prevents stacking.
    r2 = evaluate_utc_schedule(T0 + timedelta(minutes=20), 900, in_flight_slot=T0)
    assert r2["run"] is False and r2["reason"] == "job_in_flight"

    # Already-completed slot skipped.
    r3 = evaluate_utc_schedule(T0 + timedelta(minutes=5), 900, last_completed_slot=T0)
    assert r3["run"] is False and r3["reason"] == "slot_already_completed"


def test_context_snapshot_causality_leakage_and_empty_fields():
    dec = T0 + timedelta(minutes=5)
    snap = build_context_snapshot(
        feed_version="ctx-v1.0.0",
        decision_utc=dec,
        collection_started_utc=T0,
        collection_completed_utc=dec,
        interval_seconds=900,
        contract_ticker="KXBTC15M-26DEC301215-T65586.65",
        raw_fields={
            "realized_vol_15m": {"value": 0.55, "source": "bars_1m", "available_at_utc": dec.isoformat(), "bar_close_utc": (dec - timedelta(seconds=5)).isoformat()},
            "premature_bar_feat": {"value": 0.42, "source": "bars_1m", "available_at_utc": (dec - timedelta(seconds=5)).isoformat(), "bar_close_utc": dec.isoformat()},
            "blocked_source_feat": {"value": 0.33, "source": "glassnode", "available_at_utc": dec.isoformat()},
            "funding_rate": {"value": None, "available_at_utc": dec.isoformat()},
            "empty_str_feat": {"value": "", "available_at_utc": dec.isoformat()},
            "nan_feat": {"value": float("nan"), "available_at_utc": dec.isoformat()},
            "incomplete_bar_feat": {"value": 1.2, "available_at_utc": dec.isoformat(), "bar_close_utc": (dec + timedelta(seconds=1)).isoformat()},
            "future_feat": {"value": 9.9, "available_at_utc": (dec + timedelta(seconds=1)).isoformat()},
            "late_available_feat": {"value": 3.0, "available_at_utc": (dec + timedelta(seconds=10)).isoformat()},
            "result": {"value": "yes", "available_at_utc": dec.isoformat()},
            "label_24h": {"value": "up", "available_at_utc": dec.isoformat()},
            "settlement_value_dollars": {"value": "1.0000", "available_at_utc": dec.isoformat()},
            "model_probability_up": {"value": 0.72, "available_at_utc": dec.isoformat()},
        },
        source_meta={
            "bars_1m": {"available": True, "available_at_utc": (dec - timedelta(seconds=1)).isoformat()},
            "glassnode": {"available": False, "available_at_utc": None, "reason": "no_key"},
        },
    )
    assert snap["schema"] == CONTEXT_FEED_SCHEMA
    assert snap["horizon_24h_preserved"] is True
    assert snap["approved_for_execution"] is False
    assert snap["features"]["realized_vol_15m"] == 0.55
    # Empty/NaN features stay None (never imputed with 0!)
    assert snap["features"]["funding_rate"] is None
    assert snap["unavailable_features"] == ["empty_str_feat", "funding_rate", "nan_feat"]
    # Future, incomplete-bar, and forbidden columns are strictly excluded.
    assert snap["excluded_fields"]["incomplete_bar_feat"] == "incomplete_bar"
    assert snap["excluded_fields"]["premature_bar_feat"] == "available_before_bar_close"
    assert snap["excluded_fields"]["blocked_source_feat"] == "source_unavailable_or_late"
    assert "late_available_feat" in snap["excluded_fields"]
    assert snap["excluded_fields"]["result"] == "forbidden_leakage_column"
    assert snap["excluded_fields"]["label_24h"] == "forbidden_leakage_column"
    assert snap["excluded_fields"]["model_probability_up"] == "forbidden_leakage_column"
    assert "result" not in snap["features"]
    assert snap["source_availability"]["bars_1m"]["available"] is True
    assert snap["source_availability"]["glassnode"]["available"] is False
    # Separator / zero-width / alias leakage bypasses rejected!
    for bad in ("label-24h", "future close", "re\u200bsult", "y_true", "forward_return", "realized_pnl"):
        assert is_forbidden_feature(bad) is True
    assert is_forbidden_feature("realized_vol_15m") is False


def test_outcome_join_purged_split_and_train_only_transforms():
    def _snap(ticker: str, dec: datetime, feat_a: float | None, feat_const: float = 1.0) -> dict:
        return build_context_snapshot(
            feed_version="ctx-v1.0.0",
            decision_utc=dec,
            collection_started_utc=dec - timedelta(seconds=10),
            collection_completed_utc=dec,
            interval_seconds=900,
            contract_ticker=ticker,
            raw_fields={
                "feat_a": {"value": feat_a, "available_at_utc": dec.isoformat()},
                "feat_const": {"value": feat_const, "available_at_utc": dec.isoformat()},
                "feat_empty": {"value": None, "available_at_utc": dec.isoformat()},
            },
        )

    t1 = "KXBTC15M-26DEC301215-T65000"
    t2 = "KXBTC15M-26DEC301230-T65000"
    t3 = "KXBTC15M-26DEC301245-T65000"
    t_conflict = "KXBTC15M-26DEC301300-T65000"
    t_legacy = "KXBTC15M-26DEC301315-T65000"
    t_future = "KXBTC15M-26DEC301330-T65000"

    snaps = [
        _snap(t1, T0 + timedelta(minutes=5), 10.0),
        _snap(t2, T0 + timedelta(minutes=20), 20.0),
        _snap(t3, T0 + timedelta(minutes=35), 999.0),  # Eval extreme value must NOT leak into train scaler!
        _snap(t_conflict, T0 + timedelta(minutes=50), 30.0),
        _snap(t_legacy, T0 + timedelta(minutes=65), 40.0),
        _snap(t_future, T0 + timedelta(minutes=80), 50.0),
        _snap(t1, T0 + timedelta(minutes=20), 11.0),  # post-close -> skipped!
    ]
    cutoff = T0 + timedelta(minutes=120)
    settlements = [
        {"ticker": t1, "result": "yes", "floor_strike": "65000", "expiration_value": "65100", "close_time": (T0 + timedelta(minutes=15)).isoformat(), "first_received_utc": (T0 + timedelta(minutes=16)).isoformat()},
        {"ticker": t2, "result": "no", "floor_strike": "65000", "expiration_value": "64900", "close_time": (T0 + timedelta(minutes=30)).isoformat(), "first_received_utc": (T0 + timedelta(minutes=31)).isoformat()},
        {"ticker": t3, "result": "yes", "floor_strike": "65000", "expiration_value": "65200", "close_time": (T0 + timedelta(minutes=45)).isoformat(), "first_received_utc": (T0 + timedelta(minutes=46)).isoformat()},
        # Conflicting outcomes quarantined
        {"ticker": t_conflict, "result": "yes", "floor_strike": "65000", "expiration_value": "65100", "close_time": (T0 + timedelta(minutes=60)).isoformat(), "first_received_utc": (T0 + timedelta(minutes=61)).isoformat()},
        {"ticker": t_conflict, "result": "no", "floor_strike": "65000", "expiration_value": "64900", "close_time": (T0 + timedelta(minutes=60)).isoformat(), "first_received_utc": (T0 + timedelta(minutes=62)).isoformat()},
        # Legacy unverified skipped
        {"ticker": t_legacy, "result": "yes", "provenance": "legacy_unverified", "floor_strike": "65000", "expiration_value": "65100", "close_time": (T0 + timedelta(minutes=75)).isoformat(), "first_received_utc": (T0 + timedelta(minutes=76)).isoformat()},
        # Future receipt >= cutoff skipped
        {"ticker": t_future, "result": "yes", "floor_strike": "65000", "expiration_value": "65100", "close_time": (T0 + timedelta(minutes=90)).isoformat(), "first_received_utc": cutoff.isoformat()},
    ]

    joined = join_btc15_outcomes(snaps, settlements, cutoff_utc=cutoff)
    assert joined["joined_count"] == 3
    assert joined["skipped"]["conflicting_outcome"] == 1
    assert joined["skipped"]["no_finalized_outcome"] == 2  # legacy + future excluded from facts!
    assert joined["skipped"]["post_close_context"] == 1

    # Split at T0+35m with 10m embargo -> t2 (close T0+30m >= T0+25m) is PURGED!
    split = purged_time_contract_split(
        joined["joined"],
        train_end_utc=T0 + timedelta(minutes=35),
        embargo_seconds=600,
    )
    assert split["purged_count"] == 1
    assert [r["contract_ticker"] for r in split["train"]] == [t1]
    assert [r["contract_ticker"] for r in split["eval"]] == [t3]

    # Use t1 + t2 as train (no embargo) to verify train-only scaler ignores eval extreme (999.0)!
    split2 = purged_time_contract_split(
        joined["joined"],
        train_end_utc=T0 + timedelta(minutes=35),
        embargo_seconds=0,
    )
    ft = fit_transform_train_only(split2["train"], split2["eval"], ["feat_a", "feat_const", "feat_empty"])
    assert ft["active_features"] == ["feat_a"]
    assert set(ft["unavailable_columns"]) == {"feat_const", "feat_empty"}
    assert ft["train_stats"]["feat_a"]["mean"] == 15.0  # (10 + 20) / 2 — NOT contaminated by 999.0!
    assert ft["train_stats"]["feat_a"]["std"] == 5.0
    assert ft["eval_transformed"][0]["features_scaled"]["feat_a"] == pytest.approx((999.0 - 15.0) / 5.0)

    # IEEE-754 constant-column trap: [0.1, 0.1, 0.1] MUST be marked unavailable!
    ieee_train = [
        {"contract_ticker": t1, "decision_utc": T0.isoformat(), "features": {"c": 0.1}},
        {"contract_ticker": t2, "decision_utc": T0.isoformat(), "features": {"c": 0.1}},
        {"contract_ticker": t3, "decision_utc": T0.isoformat(), "features": {"c": 0.1}},
    ]
    ieee_res = fit_transform_train_only(ieee_train, [], ["c"])
    assert ieee_res["active_features"] == [] and ieee_res["unavailable_columns"] == ["c"]

    # Forbidden feature raises explicitly
    with pytest.raises(ValueError, match="forbidden_feature"):
        fit_transform_train_only(split2["train"], split2["eval"], ["result"])


def test_benchmark_reduced_feeds_and_cli(tmp_path: Path):
    snaps = [
        {"features": {"a": 1.0, "b": 2.0, "empty": None}},
        {"features": {"a": 1.5, "b": 2.5, "empty": None}},
    ]
    res = benchmark_reduced_feeds(snaps, full_features=["a", "b", "empty"], reduced_features=["a", "b"])
    assert res["byte_savings_pct"] > 0
    assert res["dropped_features"] == ["empty"]
    assert res["reduced"]["non_null_rate"] == 1.0

    inp = tmp_path / "snaps.json"
    inp.write_text(json.dumps(snaps))
    cli_out = json.loads(
        subprocess.check_output(
            [
                sys.executable,
                str(CLI_SCRIPT),
                "benchmark-feeds",
                "--input",
                str(inp),
                "--full-features",
                "a,b,empty",
                "--reduced-features",
                "a,b",
            ],
            text=True,
        )
    )
    assert cli_out["byte_savings_pct"] == res["byte_savings_pct"]
    assert is_forbidden_feature("future_close") is True
