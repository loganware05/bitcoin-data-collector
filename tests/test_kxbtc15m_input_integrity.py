"""Consumer and monitor tests. No jobs, network or real state."""

import importlib.util
import json
from pathlib import Path
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]


def gate(name):
    path = ROOT / "scripts/execution-gate" / (name + ".py")
    spec = importlib.util.spec_from_file_location(name, path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def test_explicit_false_cannot_be_promoted_by_source(tmp_path):
    status = gate("kxbtc15m_validation_status")
    for source, flag in [
        ("cf_benchmarks", False),
        ("kalshi_api", False),
        ("exchange_spot_proxy", True),
        ("cf_benchmarks", True),
    ]:
        row = dict(_day="2026-11-14", settlement_index_source=source, counts_as_edge_evidence=flag)
        with patch.object(status, "_load_ticks", return_value=[row]):
            summary = status.summarize(decision_dir=tmp_path, labels_path=None)
        assert summary["edge_eligible_calendar_days"] == 0


def test_monitor_and_consumers(tmp_path, monkeypatch):
    from datetime import datetime, timedelta
    from unittest.mock import Mock

    import kxbtc15m_monitor as monitor
    from kalshi_client import FetchResult, normalize_market
    from kxbtc15m_evidence import unique_verified, verified
    from kxbtc15m_index_provider import signed_brti

    raw = json.loads((ROOT / "tests/fixtures/kxbtc15m/market_pack.json").read_text())["markets"][0]
    now = datetime.fromisoformat(raw["updated_time"])
    raw.update(quote_time=now.isoformat(), yes_bid_size_fp=5, yes_ask_size_fp=5)
    market = normalize_market(raw)
    client = Mock()
    client.fetch_kxbtc15m_markets.return_value = FetchResult([market], [], True)

    def index(at, value=65586.65):
        return signed_brti(
            {"data": {"payload": {"id": "BRTI", "value": value, "time": now.isoformat()}}}, at
        )

    client.fetch_cf_brti_observation.return_value = index(now)
    monkeypatch.delenv("KXBTC15M_CAPTURE_DEPTH", raising=False)
    monkeypatch.setattr(monitor, "datetime", Mock(now=lambda tz: now))

    def run(**kw):
        return monitor.monitor_once(client, output_dir=tmp_path, **kw)[0]

    row = run()
    assert verified(row) and row["target_price"] == row["settlement_index"]
    assert row["approved_for_execution"] is False
    assert len(client.mock_calls) == 2
    path = next(tmp_path.glob("kxbtc15m_tick_*.json"))
    tick = json.loads(path.read_text())
    assert tick["counts_as_edge_evidence"] and tick["approved_for_execution"] is False
    status = gate("kxbtc15m_validation_status")

    def days():
        return status.summarize(decision_dir=tmp_path, labels_path=None)["edge_eligible_calendar_days"]

    assert days() == 1
    path.write_text(json.dumps(dict(tick, counts_as_edge_evidence=False)))
    assert days() == 0
    for bad in (
        dict(input_version=2),
        dict(approved_for_execution=True),
        dict(settlement_index_source="exchange_spot_proxy"),
        dict(no_ask=0.46),
        dict(counts_as_edge_evidence=False),
        dict(bid_ask_spread=None),
        dict(quote=dict(row["quote"], yes_bid_size="0")),
        dict(index_observation=dict(row["index_observation"], instrument="ETH")),
    ):
        assert not verified({**row, **bad})
    assert len(unique_verified([row, row])) == 1
    client.fetch_cf_brti_observation.return_value = index(now, 65588)
    assert not unique_verified([row, run()])
    fake = run(settlement_index=65586.65, settlement_index_source="cf_benchmarks")
    assert fake["settlement_index_source"] == "operator_supplied" and not verified(fake)
    assert fake["recommendation"] == "NO TRADE"
    client.fetch_kxbtc15m_markets.return_value.markets.append(market)
    assert not verified(run()) and days() == 0
    client.fetch_kxbtc15m_markets.return_value.markets.pop()
    raw.update(settlement_value=1, expiration_value="123", result="no")
    assert verified(run())
    now += timedelta(seconds=6)
    raw["quote_time"] = now.isoformat()
    assert "receipt_skew" in run()["reason_codes"]


def test_phase_b_attributes_verified_fills_only_in_temporary_state(tmp_path):
    import subprocess
    import sys
    from datetime import datetime

    from kxbtc15m_decision_engine import decide_from_raw_market
    from kxbtc15m_index_provider import signed_brti

    raw = json.loads((ROOT / "tests/fixtures/kxbtc15m/market_pack.json").read_text())["markets"][0]
    now = datetime.fromisoformat(raw["updated_time"])
    raw.update(
        quote_time=now.isoformat(),
        yes_bid_size_fp=5,
        yes_ask_size_fp=5,
        yes_bid_dollars=".23",
        yes_ask_dollars=".26",
        no_bid_dollars=".74",
        no_ask_dollars=".77",
    )
    q = signed_brti(
        {"data": {"payload": {"id": "BRTI", "time": now.isoformat(), "value": 65586.65}}}, now
    )
    row = decide_from_raw_market(
        raw,
        settlement_index=q.value,
        settlement_index_source=q.source,
        observation=q,
        market_received=now,
        now=now,
    )
    assert row["recommendation"] == "BUY YES"
    payload = dict(
        timestamp=now.isoformat(),
        series=row["series"],
        count=1,
        decisions=[row],
        input_version=1,
        settlement_index_source=q.source,
        counts_as_edge_evidence=True,
        approved_for_execution=False,
    )
    script = ROOT / "scripts/execution-gate/phase_b_kxbtc15m_paper_tick.py"
    for i, patch_row in enumerate(
        (
            {},
            {"bid_ask_spread": None},
            {"counts_as_edge_evidence": False},
            {"settlement_index_source": "fixture"},
        )
    ):
        payload["decisions"] = [{**row, **patch_row}]
        (tmp_path / "kxbtc15m_tick_sample.json").write_text(json.dumps(payload))
        state = tmp_path / f"simulation-{i}"
        subprocess.run(
            [
                sys.executable,
                str(script),
                "--decision-dir",
                str(tmp_path),
                "--state-dir",
                str(state),
                "--seed",
                "3",
            ],
            check=True,
            capture_output=True,
        )
        result = json.loads(next(state.glob("tick_*.json")).read_text())
        assert result["approved_for_execution"] is False
        assert result["n_edge_candidates"] == result["n_fills_attempted"] == int(i == 0)
        if i == 0:
            assert result["fills"][0]["counts_as_edge_evidence"] is True
