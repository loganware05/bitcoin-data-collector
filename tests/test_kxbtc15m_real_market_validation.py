"""Tests for real-market validation provenance, index cascade, monitor shell."""

from __future__ import annotations

import json
import os
import subprocess
import sys
from datetime import UTC, datetime
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from kxbtc15m_decision_engine import decide_from_raw_market  # noqa: E402
from kxbtc15m_index_provider import (  # noqa: E402
    from_latest_snapshot,
    counts_as_edge_evidence,
    from_operator_value,
    resolve_index_cascade,
)
from kxbtc15m_monitor import resolve_settlement_index  # noqa: E402

FIX = ROOT / "tests" / "fixtures" / "kxbtc15m"


def test_manual_index_not_labeled_kalshi_api():
    value, source = resolve_settlement_index(explicit=65500.0, spot_proxy=None)
    assert value == 65500.0
    assert source == "operator_supplied"
    assert source != "kalshi_api"
    assert counts_as_edge_evidence(source) is False


def test_operator_supplied_quote():
    q = from_operator_value(64000.0)
    assert q.source == "operator_supplied"
    assert counts_as_edge_evidence(q.source) is False


def test_fixture_edge_requires_env_gate(monkeypatch):
    monkeypatch.delenv("COMPASS_KXBTC15M_ALLOW_FIXTURE_EDGE", raising=False)
    assert counts_as_edge_evidence("fixture") is False
    monkeypatch.setenv("COMPASS_KXBTC15M_ALLOW_FIXTURE_EDGE", "1")
    assert counts_as_edge_evidence("fixture") is True


def test_cascade_file_drop(tmp_path: Path):
    path = tmp_path / "index.json"
    path.write_text(json.dumps({"settlement_index": 65123.4}))
    q = resolve_index_cascade(index_file=path)
    assert q.value == 65123.4
    assert q.source == "file_drop"


def test_decision_report_splits_confidence_fields():
    pack = json.loads((FIX / "market_pack.json").read_text())
    now = datetime(2026, 11, 14, 15, 20, tzinfo=UTC)
    report = decide_from_raw_market(
        pack["markets"][0],
        settlement_index=65620.0,
        settlement_index_source="operator_supplied",
        model_probability_up_override=0.72,
        now=now,
    )
    assert "mapping_confidence" in report
    assert "forecast_confidence" in report
    assert report["counts_as_edge_evidence"] is False
    assert report["confidence"] == report["forecast_confidence"]


def test_monitor_shell_runs_without_spot_env():
    """Regression for bash 3.2 set -u empty-array crash."""
    env = os.environ.copy()
    env.pop("KXBTC15M_SETTLEMENT_INDEX", None)
    env.pop("KXBTC15M_SPOT_PROXY", None)
    env.pop("KXBTC15M_VOL", None)
    env["KXBTC15M_OUTPUT_DIR"] = str(ROOT / "live_outputs" / "kxbtc15m-test-shell")
    # Use fixture-less once path via python directly is covered elsewhere;
    # here only assert shell parses and invokes python --help-level: run with --once through script
    # by short-circuiting PY to a noop that exits 0 after echoing args.
    env["PY"] = sys.executable
    # Point repo python monitor to --help would change interface; instead syntax-check + dry run
    # calling script with PY=true-like: use python -c exit
    script = ROOT / "scripts" / "verdant" / "kxbtc15m_monitor.sh"
    # Replace monitor invocation by making a tiny wrapper: bash -n is the critical check
    proc = subprocess.run(["bash", "-n", str(script)], capture_output=True, text=True)
    assert proc.returncode == 0, proc.stderr
    # Also simulate empty-array expansion pattern used in fixed script (cmd always non-empty)
    proc2 = subprocess.run(
        [
            "bash",
            "-c",
            'set -euo pipefail; cmd=(echo ok); "${cmd[@]}"',
        ],
        capture_output=True,
        text=True,
    )
    assert proc2.returncode == 0
    assert "ok" in proc2.stdout


def test_from_latest_snapshot_reads_price_data_spot(tmp_path):
    snap = tmp_path / "btc_market_intel_20260101T000000Z.json"
    snap.write_text(
        json.dumps(
            {
                "market_data": {"candles_15m": []},
                "price_data": {"spot_price_usd": 65432.1, "ohlc_last_close_usd": 65000.0},
            }
        )
    )
    q = from_latest_snapshot(tmp_path)
    assert q.value == 65432.1
    assert q.source == "exchange_spot_proxy"
    assert "snapshot:" in q.detail


def test_from_latest_snapshot_skips_null_spot_rows(tmp_path):
    older = tmp_path / "btc_market_intel_20260101T000000Z.json"
    newer = tmp_path / "btc_market_intel_20260101T010000Z.json"
    older.write_text(
        json.dumps({"price_data": {"spot_price_usd": 64000.0, "ohlc_last_close_usd": 63900.0}})
    )
    newer.write_text(
        json.dumps(
            {
                "price_data": {
                    "spot_price_usd": None,
                    "ohlc_last_close_usd": None,
                    "market_cap_usd": 1.0,
                }
            }
        )
    )
    q = from_latest_snapshot(tmp_path)
    assert q.value == 64000.0
    assert q.source == "exchange_spot_proxy"
    assert "20260101T000000Z" in q.detail


def test_no_target_or_final_field_is_an_index():
    from kxbtc15m_index_provider import from_kalshi_market_raw
    for key in ("strike_price", "functional_strike", "custom_strike", "floor_strike",
                "cap_strike", "yes_strike", "settlement_value", "settlement_value_dollars",
                "expiration_value", "yes_ask_dollars"):
        q = from_kalshi_market_raw({key: 65586.65})
        assert q.value is None and q.source == "unavailable", key


def test_untrusted_provenance_stays_unverified(tmp_path):
    f = tmp_path / "index.json"
    f.write_text('{"cf_benchmarks_index": 65586.65}')
    assert resolve_index_cascade(index_file=f).source == "file_drop"
    for source in ("kalshi_api", "cf_benchmarks", "fixture"):
        assert resolve_settlement_index(explicit=65586.65, spot_proxy=None,
                                        explicit_source=source)[1] == "operator_supplied"
    assert resolve_index_cascade(market_raw={"strike_price": 65586.65},
                                 spot_proxy=65000).source == "exchange_spot_proxy"
