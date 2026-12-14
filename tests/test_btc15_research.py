import json
import sqlite3
from datetime import timedelta
from types import SimpleNamespace as NS
from unittest.mock import Mock

import pytest

import kxbtc15m_capture as capture
from kxbtc15m_index_provider import BRTI_DETAIL
from kxbtc15m_research import Journal, STEP, SPAN, contract, replay, utc

T = utc("2026-11-01T05:45:00Z")
S = timedelta(seconds=1)
A = "KXBTC15M-A"


def raw(t=T, ticker=A):
    return dict(
        ticker=ticker,
        status="active",
        floor_strike=90000,
        open_time=t.isoformat(),
        close_time=(t + STEP).isoformat(),
        strike_type="greater",
    )


def market(j, t=T):
    m = contract(raw(t), t)
    j.append(t, "discover", **m)
    return m


def snapshot(j, t=T, both=True):
    j.append(
        t,
        "snapshot",
        ticker=A,
        sid=1,
        seq=1,
        source=None,
        yes=[["0.43", "5"]],
        no=[["0.55", "2"], ["0.50", "3"]] if both else [],
    )


def index(j, t=T, source="cf_benchmarks", age=0):
    j.append(
        t,
        "index",
        ticker=A,
        quote=dict(
            value=90001,
            source=source,
            instrument="BRTI",
            detail=BRTI_DETAIL,
            observed=(t - age * S).isoformat(),
            received=t.isoformat(),
        ),
    )


@pytest.fixture
def j(tmp_path):
    journal = Journal(tmp_path / "run", T, "sha")
    yield journal
    journal.close()


@pytest.mark.parametrize(
    "start", ["2026-03-08T01:45:00-05:00", "2026-11-01T01:45:00-04:00"]
)
def test_dst(start):
    t = utc(start)
    assert contract(raw(t), t + STEP - S)
    for when in (t - S, t + STEP):
        with pytest.raises(ValueError):
            contract(raw(t), when)
    with pytest.raises(ValueError):
        contract(raw(t, "KXBTC-A"), t)


def test_retries(j):
    old = NS(raw=raw(T - STEP), ticker=A, close_time=T.isoformat())
    client = Mock()
    client.fetch_kxbtc15m_markets.return_value.markets = [old]
    waits = []
    assert capture.discover(client, j, T + SPAN, lambda: T, waits.append) is None
    assert waits == [1, 2] and replay(j, T)["events"]["expired"] == 3
    client.fetch_kxbtc15m_markets.return_value.markets = [old, NS(raw=raw())]
    assert capture.discover(client, j, T + SPAN, lambda: T, waits.append)["ticker"] == A


def test_cutoff_gap_and_replacement(j):
    market(j)
    snapshot(j)
    index(j)
    before = replay(j, T)
    assert before["current_depth"]["yes_asks"] == 0.48
    delta = dict(
        ticker=A, sid=1, source=T.isoformat(), side="no", price="0.55", change="-2"
    )
    j.append(T + S, "delta", seq=2, **delta)
    assert replay(j, T + S)["current_depth"]["yes_asks"] is None
    j.append(T + 2 * S, "delta", seq=4, **delta)
    j.append(T + 3 * S, "delta", seq=5, **delta)
    index(j, T + 3 * S)
    assert replay(j, T + 3 * S)["current_depth"] is None
    snapshot(j, T + 4 * S, False)
    index(j, T + 4 * S)
    snapshot(j, T + 5 * S)
    index(j, T + 5 * S)
    assert replay(j, T) == before
    report = replay(j, T + 5 * S)
    assert report["events"]["unknown"] == report["events"]["one-sided book"] == 1
    assert report["bilateral"] == 2 and report["timely_pairs"] == 3
    assert replay(j, T + STEP)["current_market"] is None


def test_restart(tmp_path):
    path = tmp_path / "db"
    j = Journal(path, T, "sha")
    market(j)
    snapshot(j)
    j.append(T, "trade", trade_id="id")
    j.close()
    with pytest.raises(ValueError):
        Journal(path, T, "changed")
    j = Journal(path, T, "sha")
    j.append(T + S, "restart")
    j.append(T + S, "trade", trade_id="id")
    with pytest.raises(ValueError):
        j.append(T, "sleep")
    j.close()
    read = Journal(path)
    assert replay(read, T + S)["events"]["trade"] == 1
    assert replay(read, T + S)["current_depth"] is None
    with pytest.raises(sqlite3.OperationalError):
        read.append(T + 2 * S, "disconnect")
    read.close()
    assert path.stat().st_mode & 0o077 == 0


def test_missing(j):
    market(j)
    snapshot(j)
    index(j, source="fixture")
    index(j, T + 6 * S)
    index(j, T + 32 * S, age=31)
    j.append(T + 33 * S, "disconnect")
    report = replay(j, T + SPAN)
    assert len(report["missing"]) == 192
    assert report["events"]["unverified"] == 2 and report["events"]["unknown"] == 1
    assert report["bilateral_fraction"] is report["passes"] is None


@pytest.mark.parametrize(
    "windows,good,passed", [(183, 190, True), (182, 200, False), (192, 189, False)]
)
def test_gates(tmp_path, windows, good, passed):
    j = Journal(tmp_path / "test", T, "test", live=True)
    for i in range(200):
        t = T + min(i, windows - 1) * STEP
        if i < windows:
            market(j, t)
        snapshot(j, t, i < good)
        index(j, t)
    assert replay(j, T + SPAN)["passes"] is None
    j.append(T + SPAN, "end")
    report = replay(j, T + SPAN)
    assert report["passes"] is passed
    assert report["covered"] == windows and report["timely_pairs"] == 200
    j.close()


def test_session(j):
    m = market(j)
    ws = Mock()

    def packet(kind, seq, **msg):
        return json.dumps(
            dict(type=kind, sid=2, seq=seq, msg=dict(market_ticker=A, **msg))
        )

    trade = dict(
        trade_id="id",
        yes_price_dollars="0.5",
        count_fp="2",
        taker_side="yes",
        ts_ms=int(T.timestamp() * 1000),
    )
    ws.recv.side_effect = [
        packet("orderbook_snapshot", 1, yes_dollars_fp=[], no_dollars_fp=[]),
        packet("trade", 1, **trade),
        packet("trade", 3, **trade),
        packet("orderbook_delta", 3, side="yes", price_dollars="0.45", delta_fp="1"),
    ]
    pool = Mock()
    pool.submit.return_value.done.return_value = False
    capture.session(ws, m, Mock(), j, pool, lambda: T)
    report = replay(j, T)
    assert (
        report["events"]["gap"]
        == report["events"]["trade_gap"]
        == report["events"]["trade"]
        == 1
    )
    assert report["current_depth"] is None
    clock = iter([T, T, T + STEP * 2])
    ws.recv.side_effect = ["invalid after sleep"]
    capture.session(ws, m, Mock(), j, pool, lambda: next(clock))
    assert replay(j, T + STEP * 2)["events"]["sleep"] == 1


def test_only_subscribe(monkeypatch):
    ws = Mock()
    dial = Mock(return_value=ws)
    monkeypatch.setattr("websockets.sync.client.connect", dial)
    sign = Mock(return_value="dummy")
    monkeypatch.setattr(capture, "sign_kalshi_request", sign)
    capture.connect(Mock(), A)
    assert sign.call_args.kwargs["method"] == "GET"
    assert sign.call_args.kwargs["sign_path"] == "/trade-api/ws/v2"
    assert json.loads(ws.send.call_args.args[0]) == dict(
        id=1,
        cmd="subscribe",
        params=dict(channels=["orderbook_delta", "trade"], market_ticker=A),
    )


def test_forward_pair_and_silence(j):
    market(j)
    snapshot(j)
    index(j, T + S)
    assert replay(j, T + S)["timely_pairs"] == 0
    snapshot(j, T + 6 * S)
    snapshot(j, T + 7 * S)
    report = replay(j, T + 7 * S)
    assert report["timely_pairs"] == 1 and report["skew_p50_s"] == 5
    assert replay(j, T + 13 * S)["current_depth"] is None
    index(j, T + 14 * S)
    snapshot(j, T + 20 * S)
    assert replay(j, T + 20 * S)["timely_pairs"] == 1


def test_expired_delta_and_negative_quantity(j):
    market(j)
    snapshot(j)
    delta = dict(ticker=A, sid=1, seq=2, side="yes", price="0.43", change="-6")
    j.append(T + S, "delta", source=None, **delta)
    assert replay(j, T + S)["current_depth"] is None
    snapshot(j, T + 2 * S)
    j.append(T + 3 * S, "delta", source=(T - S).isoformat(), **delta)
    assert replay(j, T + 3 * S)["current_depth"] is None
    j.append(T + SPAN, "end")
    assert replay(j, T + SPAN)["passes"] is None
