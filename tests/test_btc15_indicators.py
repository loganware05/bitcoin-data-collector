import json
import math
import sys
from datetime import timedelta

import pytest

import kxbtc15m_indicators as indicators
import kxbtc15m_index_provider as provider
import kxbtc15m_research as research

T = research.utc("2026-12-14T14:00:00Z")
A = "KXBTC15M-A"


def at(seconds):
    return T + timedelta(seconds=seconds)


def discover(j, s=0, ticker=A):
    start = research.slot(at(s))
    j.append(
        at(s),
        "discover",
        ticker=ticker,
        open_time=start.isoformat(),
        close_time=(start + research.STEP).isoformat(),
        target_usd="90000",
        comparator="greater",
    )


@pytest.fixture
def journal(tmp_path):
    j = research.Journal(tmp_path / "archive", T, "test")
    discover(j)
    yield j
    j.close()


def index(j, s, value=90000, lag=0, ticker=A, source="cf_benchmarks", delay=0):
    j.append(
        at(s + delay),
        "index",
        ticker=ticker,
        quote=dict(
            value=value,
            source=source,
            detail=provider.BRTI_DETAIL,
            instrument="BRTI",
            observed=at(s - lag).isoformat(),
            received=at(s).isoformat(),
        ),
    )


def book(j, s, bid=".45", no=".45", age=0, ticker=A):
    j.append(
        at(s),
        "snapshot",
        ticker=ticker,
        source=at(s - age).isoformat() if age is not None else None,
        sid=1,
        seq=1,
        yes=[[bid, "4"]],
        no=[[no, "2"]] if no else [],
    )


def pair(j, s, ticker=A, **kw):
    index(j, s, ticker=ticker)
    book(j, s, ticker=ticker, **kw)


@pytest.mark.parametrize(
    "mid,prob,expected",
    [
        (0.52, 0.44, 8),
        (0.49, 0.43, 6),
        (0.4, 0.4, 0),
        (0.31, 0.37, -6),
        (0.55, 0.55, 0),
    ],
)
def test_signed_moves(mid, prob, expected):
    assert indicators.gap_points(0.4, mid, 0.4, prob) == expected


def test_distance_examples():
    assert indicators.distance(90020, 90000, 40) == 0.5
    assert indicators.distance(90020, 90000, 10) == 2
    for v in [0, -1, math.nan, math.inf]:
        with pytest.raises(ValueError):
            indicators.distance(90020, 90000, v)


def test_asof_and_truncated_replay(journal):
    index(journal, 5, lag=3)
    book(journal, 7)
    index(journal, 62)
    book(journal, 66, ".54", ".36")
    view = indicators.indicators(journal, at(70))
    gap = view["gap60"]
    assert gap["valid"] and gap["value"] == 9 and gap["model_change_pp"] == 0
    assert gap["index_lookback_s"] == 57 and gap["book_lookback_s"] == 59
    assert view["previous"]["model_lag_s"] == 3 and view["current"]["spread"] == 0.1
    assert view["current"]["skew_s"] == 4 and view["current"]["probability"] == 0.5
    index(journal, 69, 90100, delay=2)
    book(journal, 72)
    assert indicators.indicators(journal, at(70)) == view
    assert indicators.indicators(journal, at(72))["current"]["probability"] > 0.5


@pytest.mark.parametrize(
    "kwargs,reason",
    [
        (dict(age=None), "missing_or_invalid_quote_time"),
        (dict(no=None), "one_sided_book"),
        (dict(no=".55"), "locked_or_crossed"),
        (dict(no=".56"), "locked_or_crossed"),
        (dict(age=31), "invalid_book"),
        (dict(age=-1), "invalid_book"),
    ],
)
def test_quote_failures_do_not_change_model(journal, kwargs, reason):
    pair(journal, 0)
    pair(journal, 60, **kwargs)
    view = indicators.indicators(journal, at(60))
    assert view["gap60"]["value"] is None and view["gap60"]["reason"] == reason
    assert (
        view["current"]["probability"] == 0.5 and view["distance_default"]["value"] == 0
    )


def test_skew_staleness_and_unverified(journal):
    pair(journal, 0)
    index(journal, 60)
    book(journal, 65)
    assert indicators.indicators(journal, at(65))["gap60"]["valid"]
    book(journal, 66)
    assert indicators.indicators(journal, at(66))["gap60"]["reason"] == "receipt_skew"
    assert indicators.indicators(journal, at(91))["distance_default"]["value"] is None
    index(journal, 92, source="fixture")
    assert not indicators.indicators(journal, at(92))["distance_default"]["valid"]


def test_irregular_history_excludes_current_and_future(journal):
    values = [90000, 90005, 89998, 90010]
    for s, v in zip([0, 11, 29, 55], values):
        index(journal, s, v)
    index(journal, 70, 90020)
    view = indicators.indicators(journal, at(70))
    baseline = view["distance_default"]
    assert baseline["value"] == pytest.approx(
        20 / (90020 * 0.55 * math.sqrt(830 / 31536000))
    )
    vol = math.sqrt(
        sum(math.log(b / a) ** 2 for a, b in zip(values, values[1:])) * 31536000 / 55
    )
    fitted = view["distance_realized"]
    assert fitted["samples"] == 4 and fitted["elapsed_s"] == 55
    assert fitted["annual_volatility"] == pytest.approx(vol)
    assert fitted["value"] == pytest.approx(
        20 / (90020 * vol * math.sqrt(830 / 31536000))
    )
    index(journal, 80, 95000)
    assert indicators.indicators(journal, at(70)) == view


@pytest.mark.parametrize(
    "times,reason",
    [
        ([0, 15, 30], "insufficient_history"),
        ([0, 15, 15, 30], "insufficient_history"),
        ([0, 15, 30, 45], "zero_volatility"),
        ([0, 15, 61, 65], "sparse_history"),
    ],
)
def test_no_fallback(journal, times, reason):
    for s in times + [70]:
        index(journal, s)
    result = indicators.indicators(journal, at(70))["distance_realized"]
    assert result["reason"] == reason and result["value"] is None


def test_rollover_and_gap(journal):
    pair(journal, 0)
    assert not indicators.indicators(journal, at(0))["gap60"]["valid"]
    journal.append(at(30), "gap")
    discover(journal, 31)
    pair(journal, 60)
    assert not indicators.indicators(journal, at(60))["gap60"]["valid"]
    pair(journal, 845)
    assert indicators.indicators(journal, at(845))["current"]["final_minute"]
    discover(journal, 900, "KXBTC15M-B")
    pair(journal, 905, ticker="KXBTC15M-B")
    assert (
        indicators.indicators(journal, at(905))["gap60"]["reason"]
        == "contract_or_session_changed"
    )


def test_persistence_and_reversal_are_observations(journal):
    pair(journal, 0)
    pair(journal, 60, bid=".50", no=".40")
    pair(journal, 120, bid=".55", no=".35")
    pair(journal, 180)
    assert [
        indicators.indicators(journal, at(s))["gap60"]["value"] for s in (60, 120, 180)
    ] == [5, 5, -10]


def test_readonly_cli(tmp_path, journal, monkeypatch, capsys):
    pair(journal, 0)
    pair(journal, 60)
    journal.close()
    path = tmp_path / "archive"
    before = path.read_bytes()
    monkeypatch.setattr(
        sys, "argv", ["features", str(path), "--as-of", at(60).isoformat()]
    )
    indicators.main()
    out = json.loads(capsys.readouterr().out)
    assert out["gap60"]["value"] == 0 and out["mode"] == "observation"
    assert path.read_bytes() == before


def test_wrong_ticker_does_not_supply_index(journal):
    pair(journal, 0)
    index(journal, 60, ticker="KXBTC15M-B")
    book(journal, 60)
    result = indicators.indicators(journal, at(60))
    assert result["gap60"]["reason"] == "missing_or_stale_index"
    assert not result["distance_default"]["valid"]


def test_conflicting_history_and_no_fallback(journal):
    for s, value in [
        (0, 90000),
        (15, 90001),
        (15, 90002),
        (30, 90003),
        (45, 90001),
        (60, 90010),
    ]:
        index(journal, s, value)
    result = indicators.indicators(journal, at(60))
    assert result["distance_realized"]["reason"] == "conflicting_index"
    assert result["distance_default"]["valid"]


def test_stale_book_and_late_index(journal):
    pair(journal, 0)
    book(journal, 55, age=30)
    index(journal, 60)
    assert indicators.indicators(journal, at(60))["gap60"]["reason"] == "stale_quote"
    index(journal, 65, delay=31)
    assert indicators.indicators(journal, at(96))["distance_default"]["value"] is None
