from pathlib import Path
import sys
from types import SimpleNamespace

import pandas as pd
import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts/research"))
from kxbtc15m_replay import pnl, replay
from kxbtc15m_study import features, performance, rollover


def tick(ts, distance=10, velocity=1, bid=0.50, ask=0.52):
    return SimpleNamespace(
        ts=ts,
        distance=distance,
        v30=velocity,
        tte=300 - ts,
        yes_bid=bid,
        yes_ask=ask,
        no_bid=0.99 - bid,
        no_ask=1.01 - bid,
    )


def test_next_quote_entry_and_exit_charge_two_legs():
    ticks = [tick(0), tick(10, ask=0.51), tick(20, bid=0.80), tick(30, bid=0.76)]
    assert replay(ticks, "velocity") == ("closed", 1.05)
    assert pnl(0.5, 0.7) == 0.80
    assert pnl(0.5, 0.75, size=3, fee=0.015) == 0.65


def test_negative_side_and_missing_exit():
    ticks = [
        tick(i, distance=-12, velocity=-1, bid=b)
        for i, b in [(0, 0.50), (10, 0.50), (20, 0.18), (30, 0.19)]
    ]
    assert replay(ticks, "velocity") == ("closed", 1.25)
    ticks[-1].no_bid = float("nan")
    assert replay(ticks, "velocity") == ("missed_exit", None)
    ticks[0].v30 = 1
    assert replay(ticks[:1], "velocity") == ("no_trade", 0.0)


def test_stale_fill_and_window_denominator():
    ticks = [tick(0), tick(40)]
    assert replay(ticks, "distance") == ("unfilled", None)
    report = performance([pd.DataFrame([vars(x) for x in ticks])], 4, "distance")
    assert report["missing"] == 3
    assert report["upper"] == 0.75


def test_trailing_features_respect_gap_and_future():
    ts = [0, 20, 40, 100, 120, 140]
    g = pd.DataFrame(
        dict(
            ts=ts,
            time=pd.to_datetime(ts, unit="s", utc=True),
            settlement_index=ts,
            mid=[0.5] * 6,
        )
    )
    f = features(g)
    assert f.v30.iloc[2] == 1
    assert pd.isna(f.v30.iloc[3])
    changed = g.copy()
    changed.loc[4:, "settlement_index"] = -500
    assert features(changed).v30.iloc[2] == f.v30.iloc[2]


def test_rollover_split_never_pairs_across_midnight_boundary():
    end = pd.Timestamp("2026-12-01", tz="UTC")
    rows = []
    for i in (-1, 0):
        start = end + pd.Timedelta(minutes=15 * i)
        for sec in (5, 875):
            rows.append(
                dict(
                    contract_ticker=str(i),
                    open=start,
                    close=start + pd.Timedelta(minutes=15),
                    time=start + pd.Timedelta(seconds=sec),
                    tte=900 - sec,
                    v30=1,
                    v60=1,
                    day=start.floor("D"),
                    distance=0,
                    mid=0.50,
                    future=0.01,
                )
            )
    assert rollover(pd.DataFrame(rows), end)["pairs"] == 0
