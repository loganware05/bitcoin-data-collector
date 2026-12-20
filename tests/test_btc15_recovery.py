import json
from datetime import timedelta
from concurrent.futures import Future
from types import SimpleNamespace
from unittest.mock import Mock
import pytest
from kxbtc15m_clock import Sampler, consensus, parse, HOSTS
from kxbtc15m_recovery import Recorder, Pause, Finished
from kxbtc15m_research import Journal, SPAN, utc, replay, contract, slot, STEP

T = utc("2026-12-14T20:30:00Z")


def result(value="0"):
    return consensus([parse(k, 1, f"{value} +/- 0.01".encode()) for k in HOSTS])


@pytest.fixture
def rig(tmp_path):
    j = Journal(tmp_path / "test.sqlite", T, "fixture")
    now = SimpleNamespace(t=0, shift=0, stop=False)
    mono = lambda: now.t

    def make():
        return Recorder(
            j,
            Sampler(tmp_path / "audit", probe=result, monotonic=mono),
            tmp_path / "status.json",
            lambda: not now.stop,
            wall=lambda: T + timedelta(seconds=now.t + now.shift),
            mono=mono,
        )

    yield make(), now, j, make
    j.close()


def resume(r):
    t = r.clock()
    r.append(t, "restart")
    op = slot(t)
    m = contract(
        dict(
            ticker="KXBTC15M-X",
            status="active",
            floor_strike=80000,
            open_time=op.isoformat(),
            close_time=(op + STEP).isoformat(),
            strike_type="greater",
        ),
        t,
    )
    r.append(t, "discover", **m)
    r.append(t, "delta", bad=True)
    assert not r.ready
    r.append(
        t,
        "snapshot",
        ticker=m["ticker"],
        sid=1,
        seq=1,
        source=None,
        yes=[["0.5", "5"]],
        no=[["0.45", "5"]],
    )
    assert r.state == "Healthy"


@pytest.mark.parametrize("duration", [1748, 2846])
def test_outage_recovery_and_replay(rig, duration):
    r, n, j, make = rig
    r.accept(0, result())
    resume(r)
    for i in range(1, duration):
        n.t = i
        if i == 900:
            with pytest.raises(Pause):
                r.clock()
        if i >= r.due:
            r.accept(i, result("bad"))
        if i < 900:
            t = r.clock()
            if i % 10 == 0:
                r.append(
                    t,
                    "delta",
                    ticker="KXBTC15M-X",
                    sid=1,
                    seq=1 + i // 10,
                    source=None,
                    side="yes",
                    price="0.5",
                    change="1",
                )
        else:
            with pytest.raises(Pause):
                r.append(T, "delta")
        if i == 181:
            assert r.state == "Degraded"
    assert r.state == "Paused"
    n.t = duration
    r.accept(n.t, result())
    resume(r)
    assert make().failure == "expired" or make().failure == "insufficient"
    a = replay(j, T + SPAN)
    assert a == replay(j, T + SPAN)
    assert a["events"] == dict(restart=2, discover=2, snapshot=2, delta=89)
    assert r.end == T + SPAN


def test_stop_expiry_and_clock_steps(rig):
    r, n, j, make = rig
    r.accept(0, result(".1"))
    resume(r)
    with pytest.raises(Pause):
        r.accept(0, result("-.1"))
    assert r.failure == "regression"
    n.t = 2
    r.accept(2, result())
    n.shift = 15
    with pytest.raises(Pause):
        r.clock()
    assert r.failure == "discontinuity"
    n.stop = True
    with pytest.raises(Finished):
        r.clock()
    assert r.state == "Ended" and make().ended


def test_inflight_invalidation_and_failed_audit(rig):
    r, n, j, _ = rig
    pool = Mock()
    future = Future()
    pool.submit.return_value = future
    r.poll(pool)
    n.t = 40
    with pytest.raises(Pause):
        r.clock()
    future.set_result((40, result()))
    r.poll(pool)
    assert r.offset is None
    broken = Future()
    broken.set_exception(OSError())
    r.future = broken
    with pytest.raises(OSError):
        r.poll(pool)
    assert r.offset is None and r.state == "Paused"


def test_end_marker_once(rig):
    r, n, j, make = rig
    n.t = SPAN.total_seconds() - 2
    r = make()
    r.accept(n.t, result())
    n.t += 2
    with pytest.raises(Finished):
        r.clock()
    with pytest.raises(Finished):
        make().clock()
    assert [k for _, k, _ in j.events(T + SPAN)] == ["end"]


def test_startup_and_backoff(rig):
    r, n, j, _ = rig
    for delay in [30, 60, 120, 180, 180]:
        r.accept(n.t, result("bad"))
        assert r.due == n.t + delay
        with pytest.raises(Pause):
            r.clock()
        for _ in range(delay // 10):
            n.t += 10
            r.check()
    assert json.loads(r.status.read_text())["recorder"] == "Paused"
    assert not list(j.events(T + SPAN))


def test_operator_unwinds_socket_and_reacquires(rig, monkeypatch):
    import time
    import kxbtc15m_recovery as recovery
    from contextlib import contextmanager

    r, n, j, _ = rig
    live = []
    closed = []

    @contextmanager
    def connect(client, ticker):
        assert not live
        live.append(ticker)
        try:
            yield object()
        finally:
            closed.append(live.pop())

    def run_session(ws, market, client, journal, pool, clock):
        t = clock()
        journal.append(
            t,
            "snapshot",
            ticker="KXBTC15M-X",
            sid=1,
            seq=1,
            source=None,
            yes=[["0.5", "5"]],
            no=[["0.45", "5"]],
        )
        if not closed:
            n.shift += 2
        else:
            n.stop = True
        clock()

    monkeypatch.setattr(recovery, "session", run_session)

    def wait(seconds):
        n.t += seconds
        assert n.t < 100
        time.sleep(0.001)

    client = Mock()
    client.fetch_kxbtc15m_markets.return_value.markets = [
        SimpleNamespace(
            raw=dict(
                ticker="KXBTC15M-X",
                status="active",
                floor_strike=80000,
                open_time=T.isoformat(),
                close_time=(T + STEP).isoformat(),
                strike_type="greater",
            )
        )
    ]
    r.run(client, connect, wait)
    assert len(closed) == 2 and not live
    assert [k for _, k, _ in j.events(T + SPAN)] == [
        "restart",
        "discover",
        "snapshot",
    ] * 2
