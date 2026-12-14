import json
import sys
from datetime import timedelta
import pytest
import kxbtc15m_context as ctx
import kxbtc15m_research as research
import kxbtc15m_index_provider as provider

T = research.utc("2026-12-14T15:00:00Z")
A = "KXBTC15M-A"


def at(s):
    return T + timedelta(seconds=s)


def stamp(s):
    return at(s).isoformat()


def discover(j, s=0, ticker=A):
    j.append(
        at(s),
        "discover",
        ticker=ticker,
        open_time=stamp(s),
        close_time=stamp(s + 900),
        target_usd="65000",
        comparator="greater_or_equal",
    )


@pytest.fixture
def j(tmp_path):
    journal = research.Journal(tmp_path / "archive", T, "test")
    discover(journal)
    yield journal
    journal.close()


def row(kind, s, **kw):
    return dict(kind=kind, ticker=A, received=stamp(s), **kw)


def proof(kind, s, **kw):
    return row(kind, s, verified=True, reference="synthetic", **kw)


def output(j, s, rows=(), disabled=()):
    evidence = dict(version=1, run_id=j.meta["run_id"], records=rows)
    return ctx.context(j, at(s), evidence, disabled)["context_v1"]


def rules():
    return proof(
        "rules",
        0,
        grid=[stamp(s) for s in [845, 860, 875, 890]],
        weights="equal",
        rounding="none",
        index="BRTI",
        target_usd="65000",
        close_time=stamp(900),
        comparator="greater_or_equal",
    )


def sample(s):
    return row("brti", s, source=stamp(s), verified=True, original=True, value="65010")


def test_grid(j):
    rows = [rules(), *[sample(s) for s in (845, 860, 875, 890)]]
    j.append(
        at(860),
        "index",
        ticker=A,
        quote=dict(
            value=65005,
            observed=stamp(859),
            received=stamp(860),
            source="cf_benchmarks",
            instrument="BRTI",
            detail=provider.BRTI_DETAIL,
        ),
    )
    assert output(j, 839, rows)["closing"]["reason"] == "before_final_minute"
    assert output(j, 840, rows)["closing"]["value"] == 65000
    half = output(j, 860, rows)["closing"]
    assert (
        half["value"] == 64990
        and half["fraction"] == 0.5
        and half["index_minus_required_usd"] == 15
    )
    assert output(j, 890, rows)["closing"]["reason"] == "await_settlement"
    assert output(j, 860, rows[:2])["closing"]["reason"] == "missing_samples"


@pytest.mark.parametrize(
    "change",
    [
        dict(weights="other"),
        dict(verified=False),
        dict(rounding="cents"),
        dict(index="spot"),
        dict(target_usd=1),
        dict(comparator="greater"),
        dict(grid=[stamp(845)] * 2),
    ],
)
def test_unverified_rules(j, change):
    assert output(j, 845, [rules() | change, sample(845)])["closing"]["value"] is None


def test_revision_and_late_sample(j):
    records = [rules(), sample(845) | dict(received=stamp(850))]
    assert not output(j, 845, records)["closing"]["valid"]
    records.append(sample(845) | dict(original=False, received=stamp(851)))
    assert not output(j, 851, records)["closing"]["valid"]


def trade(j, s, seq, side="yes", size=75):
    j.append(
        at(s),
        "trade",
        venue="kalshi",
        trade_id=str(seq),
        ticker=A,
        sid=1,
        seq=seq,
        side=side,
        size=str(size),
        source=stamp(s),
    )


def kcert(n=2):
    return proof(
        "kalshi_coverage",
        90,
        start=stamp(30),
        through=stamp(90),
        complete=True,
        first_seq=2,
        sid=1,
        count=n,
    )


def test_flow_and_prior(j):
    trade(j, 30, 1, size=50)
    trade(j, 40, 2)
    trade(j, 41, 2)
    trade(j, 70, 3, "no", 25)
    f = output(j, 90, [kcert()])["flow"]
    assert (
        f["value"] == 0.5 and f["prior_p95_contracts"] == 50 and f["large_prints"] == 1
    )
    assert output(j, 90)["flow"]["value"] is None
    j.append(at(80), "trade_gap", ticker=A)
    assert output(j, 90, [kcert()])["flow"]["reason"] == "interrupted_flow"


def test_flow_coverage(j):
    assert output(j, 90, [kcert(0)])["flow"]["reason"] == "zero_volume"
    trade(j, 61, 2)
    trade(j, 62, 4)
    assert output(j, 90, [kcert()])["flow"]["reason"] == "trade_gap"
    assert not output(j, 90, [kcert() | dict(complete=False)])["flow"]["valid"]
    assert not output(j, 45, [kcert()])["flow"]["valid"]


def snap(j, s, no=True):
    j.append(
        at(s),
        "snapshot",
        ticker=A,
        sid=1,
        seq=1,
        source=stamp(s),
        yes=[[".45", "3"]],
        no=[[".5", "6"], [".45", "3"]] if no else [],
    )


def test_liquidity(j):
    snap(j, 0)
    for s, seq, size in [(30, 2, "-4"), (69, 3, "1")]:
        j.append(
            at(s),
            "delta",
            source=stamp(s),
            ticker=A,
            sid=1,
            seq=seq,
            side="no",
            price=".5",
            change=size,
        )
    result = output(j, 70)["liquidity"]
    assert result["value"] == 0.05
    assert (
        result["yes"]["ask_restored_contracts"] == 1
        and result["yes"]["ask_contracts"] == 3
    )
    assert result["yes"]["five_ask"] == 0.52 and result["no"]["thin"]
    assert not output(j, 100)["liquidity"]["valid"]
    snap(j, 101, False)
    assert output(j, 101)["liquidity"]["reason"] == "one_sided_book"


def spot(s, key, p, qty, maker):
    return row(
        "coinbase",
        s,
        source=stamp(s),
        product="BTC-USD",
        trade_id=key,
        price=p,
        btc=qty,
        maker=maker,
    )


def ccert():
    return proof(
        "coinbase_coverage",
        90,
        product="BTC-USD",
        start=stamp(0),
        through=stamp(90),
        first_id=10,
        count=2,
        complete=True,
    )


def test_spot(j):
    a = spot(10, 10, 64990, 1, "sell")
    b = spot(60, 11, 65010, 3, "buy")
    rows = [ccert(), a, b, a]
    out = output(j, 90, rows)["vwap"]
    assert out["value"] == 65005 and out["volume_btc"] == 4
    assert out["spot_minus_vwap_usd"] == out["vwap_minus_target_usd"] == 5
    assert out["slope_usd_per_minute"] == 15 and out["crossing_print_btc"] == 3
    assert out["aggressive_buy_btc"] == 1 and out["aggressive_sell_btc"] == 3
    assert output(j, 90, rows + [spot(91, 12, 65030, 5, "sell")])["vwap"] == out
    discover(j, 900, "KXBTC15M-B")
    assert not output(j, 905, rows)["vwap"]["valid"]


@pytest.mark.parametrize(
    "change",
    [
        dict(btc=0),
        dict(received=stamp(91)),
        dict(received=stamp(45)),
        dict(trade_id=8),
        dict(product="ETH-USD"),
        dict(source=stamp(-1)),
    ],
)
def test_incomplete_spot(j, change):
    rows = [
        ccert(),
        spot(10, 10, 64990, 1, "sell") | change,
        spot(60, 11, 65010, 3, "buy"),
    ]
    assert output(j, 90, rows)["vwap"]["value"] is None


def test_switches_and_cli(j, tmp_path, monkeypatch, capsys):
    snap(j, 0)
    base = output(j, 0)
    for key in ctx.UNITS:
        result = output(j, 0, disabled=[key])
        assert result.pop(key)["reason"] == "disabled"
        assert result == {k: v for k, v in base.items() if k != key}
    j.close()
    path = tmp_path / "archive"
    before = path.read_bytes()
    monkeypatch.setattr(
        sys, "argv", ["context", str(path), "--as-of", stamp(0), "--disable", "vwap"]
    )
    ctx.main()
    assert json.loads(capsys.readouterr().out)["context_v1"]["liquidity"]["valid"]
    assert path.read_bytes() == before


def test_no_early_or_reused_coverage(j):
    trade(j, 45, 2)
    trade(j, 70, 3, "no", 25)
    early = kcert() | dict(received=stamp(89))
    assert not output(j, 90, [early])["flow"]["valid"]
    past = kcert() | dict(received=stamp(89), through=stamp(89))
    assert output(j, 90, [past, kcert()])["flow"]["value"] == 0.5
    assert not output(j, 90, [kcert(), kcert()])["flow"]["valid"]
    with pytest.raises(ValueError, match="wrong_evidence"):
        ctx.context(j, at(90), dict(version=1, run_id="other", records=[]))


def test_other_ticker_delta_cannot_refill(j):
    snap(j, 0)
    for seq, s, ticker, size in [(2, 55, A, "-2"), (3, 60, "KXBTC15M-B", "2")]:
        j.append(
            at(s),
            "delta",
            source=stamp(s),
            ticker=ticker,
            sid=1,
            seq=seq,
            side="yes",
            price=".45",
            change=size,
        )
    book = output(j, 60)["liquidity"]
    assert book["top_bid_imbalance"] == pytest.approx(-5 / 7)
    assert book["no"]["ask_restored_contracts"] == 0
