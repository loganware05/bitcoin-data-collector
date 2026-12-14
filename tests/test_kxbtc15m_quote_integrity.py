"""Synthetic quotes isolate arithmetic from verified evidence."""

import json
from datetime import datetime, timedelta
from pathlib import Path

import pytest

from kxbtc15m_decision_engine import decide_from_raw_market

FIX = Path(__file__).parent / "fixtures/kxbtc15m"
BASE = json.loads((FIX / "market_pack.json").read_text())["markets"][0]
NOW = datetime.fromisoformat(BASE["updated_time"])
MARKET = dict(BASE, quote_time=NOW.isoformat(), yes_bid_size_fp="3.5", yes_ask_size_fp="5")


def score(raw, p=0.39, receipt=NOW):
    return decide_from_raw_market(
        raw, settlement_index=65620, now=NOW, market_received=receipt, model_probability_up_override=p
    )


@pytest.mark.parametrize("remove", [[], ["no"], ["yes"], ["yes", "no"]])
def test_symmetry(remove):
    raw = MARKET.copy()
    for side in remove:
        del raw[side + "_ask_dollars"]
    r = score(raw)
    assert (r["yes_ask"], r["no_ask"], r["bid_ask_spread"]) == (0.54, 0.52, 0.06)
    assert (r["yes_net_edge"], r["no_net_edge"]) == (-0.17, 0.07)
    assert r["liquidity_score"] == score(MARKET)["liquidity_score"]
    assert r["recommendation"] == "NO TRADE"
    assert r["counts_as_edge_evidence"] is False
    for side in ("yes", "no"):
        assert r["quote"][side + "_origin"] == ("derived" if side in remove else "observed")
    assert score(raw, 0.66)["recommendation"] == "BUY YES"
    assert score(raw, 0.659999)["recommendation"] == "NO TRADE"
    assert score(raw, 0.660001)["recommendation"] == "BUY YES"


@pytest.mark.parametrize(
    "change",
    [
        {"yes_bid_dollars": None},
        {"yes_bid_dollars": "NaN"},
        {"no_bid_dollars": "46"},
        {"no_bid_dollars": True},
        {"yes_bid": 49},
        {"no_ask_dollars": ".46"},
        {"yes_bid_size_fp": 0},
        {"yes_ask_size_fp": "inf"},
        {"no_bid_size_fp": "4"},
        {"strike_price": 65587},
        {"series_ticker": "KXBTC"},
        {"ticker": "KXBTC-WRONG"},
        {"event_ticker": "OTHER"},
        {"open_time": None},
        {"close_time": None},
        {"open_time": "2026-11-14T15:15:00"},
        {"quote_time": None},
        {"quote_time": "2026-11-14T15:19:29Z"},
        {"quote_time": "2026-11-14T15:20:01Z"},
        {"status": "finalized"},
        {"yes_ask_dollars": "oops"},
        {"no_bid_dollars": "-.46"},
        {"yes_bid_dollars": "1e900"},
    ],
)
def test_invalid_input_abstains(change):
    r = score({**MARKET, **change}, 0.35)
    assert r["recommendation"] == "NO TRADE" and r["reason_codes"]
    assert r["yes_net_edge"] is r["no_net_edge"] is r["net_edge"] is None


def test_missing_or_late_receipt():
    for receipt in (None, NOW + timedelta(seconds=1), NOW - timedelta(seconds=1)):
        assert score(MARKET, 0.35, receipt)["recommendation"] == "NO TRADE"


def test_explicit_cent_units():
    raw = {k: v for k, v in MARKET.items() if not k.endswith("_dollars")}
    assert score(dict(raw, yes_bid=48, no_bid=46))["no_ask"] == 0.52


@pytest.mark.parametrize("case", json.loads((FIX / "quote_integrity.json").read_text()))
def test_shared_book(case):
    from kxbtc15m_quotes import top_of_book

    raw = {k: v for k, v in MARKET.items() if not k.endswith(("_dollars", "_size_fp"))}
    if case.get("blocked"):
        with pytest.raises(ValueError):
            top_of_book(case)
    else:
        r = score({**raw, **top_of_book(case)})
        assert (r["yes_ask"], r["no_ask"]) == (case["yes"], case["no"])
