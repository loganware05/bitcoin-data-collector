import json
from decimal import Decimal

import pytest

from kxbtc15m_timed import Window, candidate, score, STEP, SPAN, utc, SECOND, summarize
from kxbtc15m_index_provider import BRTI_DETAIL

T = utc("2026-01-01T00:00:00Z")
K = "KXBTC15M-A"


def at(s):
    return T + s * SECOND


def tick(s, d):
    return dict(
        timestamp=at(s).isoformat(),
        contract_ticker=K,
        open_time_utc=T.isoformat(),
        close_time_utc=(T + STEP).isoformat(),
        series="KXBTC15M",
        approved_for_execution=False,
        counts_as_edge_evidence=True,
        settlement_index_source="cf_benchmarks",
        settlement_index=50000 + d,
        target_price=50000,
        yes_bid=0.48,
        no_bid=0.50,
        yes_ask=0.50,
        no_ask=0.52,
    )


def snapshot():
    return dict(
        ticker=K,
        sid=1,
        seq=1,
        source=None,
        yes=[[".48", "2"]],
        no=[[".50", "2"], [".49", "3"]],
    )


def delta(q, seq=2):
    return dict(ticker=K, sid=1, seq=seq, source=None, side="no", price=".50", change=q)


def events():
    return [
        (0, "clock", dict(until=at(900).isoformat())),
        (
            0,
            "discover",
            dict(
                ticker=K,
                open_time=T.isoformat(),
                close_time=at(900).isoformat(),
                target_usd="50000",
            ),
        ),
        (390, "monitor", tick(390, -1)),
        (420, "snapshot", snapshot()),
        (
            420,
            "index",
            dict(
                ticker=K,
                quote=dict(
                    value=50010,
                    source="cf_benchmarks",
                    instrument="BRTI",
                    detail=BRTI_DETAIL,
                    observed=at(420).isoformat(),
                    received=at(420).isoformat(),
                ),
            ),
        ),
        (420, "monitor", tick(420, 10)),
    ]


def run(rows):
    w = Window(T)
    for sec, kind, data in rows:
        w.event(at(sec), kind, data)
    w.finish(w.close)
    return w


@pytest.mark.parametrize(
    "left,age,prior,d,expected",
    [
        (480, 30, 0, 20, "yes"),
        (180, 55, 0, -20, "no"),
        (480.001, 30, 0, 10, None),
        (179.999, 30, 0, 10, None),
        (300, 29, 0, 1, None),
        (300, 56, 0, 1, None),
        (300, 40, 1, 1, None),
        (300, 40, 1, 0, None),
        (300, 40, 2, 1, None),
        (300, 40, 0, 20.01, None),
    ],
)
def test_candidate(left, age, prior, d, expected):
    t = at(900 - left)
    assert candidate([(t - age * SECOND, prior)], t, d, 0, at(900)) == expected


def test_lock():
    rows = events()
    rows[3][2]["no"] = []
    rows[-1][2]["yes_ask"] = None
    w = run(rows + [(421, "snapshot", snapshot()), (435, "monitor", tick(435, 11))])
    assert w.signal["stamp"] == at(420) and w.comparator == (at(435), "yes")
    assert set(w.results.values()) == {"missing_ask"}
    assert summarize([w])["delays_ms"]["1000"]["fraction"] == 0


@pytest.mark.parametrize(
    "extra,outcome",
    [
        ([(421, "delta", delta("-2"))], "price_moved"),
        ([(421, "delta", delta("-1.5"))], "insufficient_size"),
        ([(421.001, "delta", delta("-2"))], "success"),
        ([(421, "delta", delta("-1", 3))], "gap"),
        ([(421, "snapshot", snapshot())], "gap"),
        ([(421, "disconnect", {})], "gap"),
    ],
)
def test_asof(extra, outcome):
    w = run(events() + extra)
    assert w.results[250] == "success" and w.results[1000] == outcome
    assert w.signal["spread"] == Decimal(".02") and w.signal["size"] == 2


def test_clock_stale_and_gap():
    rows = events()
    rows[0][2]["until"] = at(421).isoformat()
    assert run(rows).results[1000] == "clock"
    assert run(rows[1:]).results[1000] == "clock"
    rows = events()
    rows[3] = (415.5, "snapshot", snapshot())
    assert run(rows).results[1000] == "stale"
    assert run([(0, "monitor_gap", {})] + events()).results[1000] == "incomplete"
    assert not run([(420, "monitor", tick(420, 10))]).seen


def test_replay(tmp_path):
    path = tmp_path / "fixture.jsonl"

    def write(rows):
        lines = [dict(schema="btc15-timed-synthetic-v1", start=T.isoformat())]
        lines.extend([at(sec).isoformat(), kind, data] for sec, kind, data in rows)
        path.write_text("".join(json.dumps(line) + "\n" for line in lines))

    end = (SPAN.total_seconds(), "end", {})
    write(events() + [end])
    before = path.read_bytes()
    report = score(path)
    assert report == score(path) and before == path.read_bytes()
    a = report["total"]
    assert (
        a["signals"]
        == a["matched"]
        == a["timed_pairs"]
        == a["pairs"]
        == a["covered"]
        == a["bilateral"]
        == 1
    )
    assert a["missing"] == 191 and a["delays_ms"]["1000"]["fraction"] == 1
    assert report["days"][1]["delays_ms"]["1000"]["fraction"] is None
    assert report["p1_passes"] is None
    for rows in [
        events(),
        events() + [end, end],
        events() + [(419, "gap", {}), end],
        events() + [(421, "monitor", dict(tick(421, 1), target_price=1)), end],
    ]:
        write(rows)
        with pytest.raises(ValueError):
            score(path)


def test_missing_monitor_ask_even_with_book():
    rows = events()
    rows[-1][2]["yes_ask"] = None
    assert run(rows).results[1000] == "missing_ask"


def test_no_side_and_latest_history():
    rows = events()
    rows[-1][2]["settlement_index"] = 49990
    w = run(rows)
    assert w.comparator == (at(420), "no")
    assert w.signal["ask"] == Decimal(".52")
    assert w.results[1000] == "success"
    assert candidate([(at(370), 1), (at(390), 11)], at(420), 10, 0, at(900)) is None


def test_expired_clock_and_new_snapshot():
    rows = events()
    rows[0][2]["until"] = at(419).isoformat()
    rows.insert(3, (419, "clock", dict(until=at(900).isoformat())))
    assert run(rows).results[1000] == "clock"


def test_no_signal_and_missing_are_distinct():
    rows = events()
    rows[-1][2]["settlement_index"] = 50000
    result = summarize([run(rows), Window(T + STEP)])
    assert result["no_signal"] == result["missing_monitor"] == 1
    assert result["signals"] == 0
