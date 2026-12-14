"""Deterministic synthetic validation. No credentials or real observation files."""

import json
from datetime import timedelta
from decimal import Decimal
from pathlib import Path

import pytest
import kxbtc15m_validation as study
import kxbtc15m_paper_eval as paper
import kxbtc15m_index_provider as provider
import kxbtc15m_research as research

T = research.utc("2026-01-01T00:00:00Z")
DAY = timedelta(days=1)
S = timedelta(seconds=1)
DATES = [T + d * DAY for d in (0, 1, 2, 4, 5)]
A = "KXBTC15M-0"
FEES = dict(
    series="KXBTC15M",
    verified=True,
    reference="synthetic",
    type="quadratic",
    rounding="centicent",
    multiplier="1",
    events={f"KXBTC15M-{i}": None for i in range(16)},
)


def sample(op=T, ticker=A, up=True, thin=False):
    def stamp(sec):
        return (op + sec * S).isoformat()

    yield op, "discover", dict(
        ticker=ticker,
        target_usd="65000",
        open_time=stamp(0),
        close_time=stamp(900),
        comparator="greater_or_equal",
    )
    for offset in (300, 600, 720, 855):
        for sec in (offset - 60, offset, offset + 1, offset + 2, offset + 3):
            if sec >= 900:
                continue
            yes, no = (
                (".48", ".48")
                if sec < offset
                else ((".55", ".41") if up else (".41", ".55"))
            )
            size = "4" if thin and sec == offset + 1 else "5"
            yield op + sec * S, "snapshot", dict(
                ticker=ticker,
                source=stamp(sec),
                seq=sec,
                sid=1,
                yes=[[yes, size]],
                no=[[no, size]],
            )
            if sec <= offset:
                value = 65000 if sec < offset else 65100 if up else 64900
                yield op + sec * S, "index", dict(
                    ticker=ticker,
                    quote=dict(
                        value=value,
                        source="cf_benchmarks",
                        instrument="BRTI",
                        detail=provider.BRTI_DETAIL,
                        observed=stamp(sec),
                        received=stamp(sec),
                    ),
                )


def outcome(op=T, ticker=A, up=True):
    return dict(
        contract_ticker=ticker,
        target_price=65000,
        timestamp=(op + 900 * S).isoformat(),
        kalshi_result="yes" if up else "no",
        status="finalized",
        settlement_index_source="kalshi_api",
        finalized_at=(op + 902 * S).isoformat(),
        received=(op + 905 * S).isoformat(),
    )


def fixture(folder):
    lock = study.register(DATES, "fixture", FEES, T - DAY)
    paths = []
    labels = []
    for start in (0, 2):
        path = folder / f"run-{start}.sqlite"
        paths.append(path)
        j = research.Journal(path, T + start * DAY, "synthetic")
        for i in range(4 * start, 4 * start + 8):
            op = T + (i // 4) * DAY + (i % 4) * research.STEP
            ticker = f"KXBTC15M-{i}"
            for t, kind, data in sample(op, ticker, i % 2 == 0):
                j.append(t, kind, **data)
            if i != 15:
                labels.append(outcome(op, ticker, (i % 2 == 0) != (i == 13)))
        j.close()
    file = folder / "labels.json"
    file.write_text(json.dumps(dict(source="fixture", rows=labels)))
    return lock, paths, file


def test_frozen_end_to_end(tmp_path):
    lock, paths, file = fixture(tmp_path)
    before = [study.file_hash(p) for p in paths]
    report = study.evaluate(lock, study.digest(lock), paths, file, DATES[-1])
    assert report == study.evaluate(
        lock, study.digest(lock), paths[::-1], file, DATES[-1]
    )
    assert before == [study.file_hash(p) for p in paths]
    assert report["live_money"] == "DENIED" and not report["gates"]["dual_floor_met"]
    assert report["conclusion"] == "fixture_only" and not report["strategy_change"]
    for band in report["bands"].values():
        assert band["scheduled"] == 192 and band["eligible"] == 8
        assert band["labels"] == {"settled": 7, "pending": 1}
        assert band["exclusions"] == {"missing": 184}
        assert {x["n"] for x in band["metrics"].values()} == {7}
        assert band["paired"]["days"] == 2 and band["paired"]["interval"]
    primary = report["bands"]["300"]
    assert primary["paper"]["base"]["A"]["decisions"] == {"NO TRADE": 8}
    assert primary["paper"]["base"]["B"]["settlement"]["unresolved"] == 1
    assert primary["next_quote"]["n"] == 8
    assert report["bands"]["45"]["next_quote"]["n"] == 0
    assert len(report["rows"]["300"]) == 384
    assert all(row["phase"] == "test" for row in report["rows"]["300"] if "pred" in row)
    json.dumps(report, allow_nan=False)


def test_registration_and_provenance(tmp_path):
    lock, paths, file = fixture(tmp_path)
    with pytest.raises(ValueError, match="registration"):
        study.evaluate(
            lock | dict(source="journal"), study.digest(lock), paths, file, T
        )
    with pytest.raises(ValueError, match="registration"):
        changed = lock | dict(code={})
        study.evaluate(changed, study.digest(changed), paths, file, T)
    with pytest.raises(ValueError, match="before"):
        study.register(DATES, "journal", FEES, T)
    with pytest.raises(ValueError, match="ordered"):
        study.register(DATES[::-1], "fixture", FEES, T)
    real = study.register(DATES, "journal", FEES, T - DAY)
    with pytest.raises(ValueError, match="provenance"):
        study.evaluate(real, study.digest(real), paths, file, DATES[-1])
    with pytest.raises(ValueError, match="cutoff"):
        study.evaluate(real, study.digest(real), paths, file, T)
    with pytest.raises(ValueError, match="duplicate"):
        study.evaluate(lock, study.digest(lock), paths * 2, file, T)


def test_asof_and_first_thin_book():
    events = list(sample(thin=True))
    row = study.checkpoints(T, events)[300]
    earlier = study.checkpoints(T, [e for e in events if e[0] <= T + 600 * S])[300]
    assert row["selected"] == (T + 600 * S).isoformat() and row["mid"] == earlier["mid"]
    assert row["books"]["1"]["received"] == (T + 601 * S).isoformat()
    assert paper.simulate(row, 0.9, "base", Decimal(1))["status"] == "missed"
    assert paper.simulate(row, 0.9, "delayed", Decimal(1))["status"] == "filled"
    late = [(T + 601 * S if t == T + 600 * S else t, k, d) for t, k, d in events]
    assert study.checkpoints(T, late)[300]["reason"]
    assert (
        study.checkpoints(
            T,
            events
            + [(T + 899 * S, "discover", events[0][2] | dict(ticker="KXBTC15M-X"))],
        )[300]
        == row
    )


def test_interruption_no_recovery_fill():
    events = list(sample())
    events.append((T + 600.5 * S, "disconnect", {}))
    row = study.checkpoints(T, sorted(events, key=lambda e: e[0]))[300]
    assert not row["reason"] and not row["books"]


def test_unavailable_and_conflicting_labels():
    row = dict(ticker=A, open=T.isoformat(), target="65000")
    yes = outcome()
    for change in (
        dict(status="pending"),
        dict(received=(T + DAY).isoformat()),
        dict(finalized_at=None),
        dict(settlement_index_source="fixture"),
    ):
        assert study.label(row, {A: [yes | change]}, T + DAY) == (None, "pending")
    for change in (
        dict(target_price=64999),
        dict(timestamp=T.isoformat()),
        dict(kalshi_result="no"),
        dict(outcome_up=False),
    ):
        assert study.label(row, {A: [yes, yes | change]}, T + DAY) == (
            None,
            "conflicting",
        )
    assert study.label(row, {A: [yes, yes]}, T + DAY) == (1, "settled")


def test_fees_prices_payout_and_unresolved_bounds():
    rate = paper.multiplier(FEES, A)
    assert paper.multiplier(FEES | dict(events={A: "2"}), A) == 2
    assert paper.multiplier(FEES, "unknown") is None
    assert paper.fee(Decimal(".5"), rate) == Decimal(".0875")
    assert paper.fee(Decimal(".51"), rate) == Decimal(".0875")
    row = study.checkpoints(T, sample())[300]
    assert paper.simulate(row, 0.9, "base", None)["status"] == "unverified_fee"
    fill = paper.simulate(row, 0.9, "legacy_2c", None)
    assert fill["entry"] == 0.59 and fill["entry_fee"] == 0.1
    assert fill["early_exit"] == pytest.approx(5 * (0.48 - 0.59) - 0.2)
    assert fill["settlement"] is None
    bounds = paper.summary([fill], 2)["settlement"]
    assert bounds["closed_net"] is None and bounds["settlement_bounds"] == [-3.05, 1.95]
    row["y"] = 0
    no = paper.simulate(row, 0.1, "legacy_2c", None)
    assert no["side"] == "no" and no["settlement"] == pytest.approx(
        5 * (1 - 0.45) - 0.1
    )
    stressed = paper.simulate(row, 0.9, "adverse", rate)
    assert stressed["entry"] == 0.60 and stressed["bid"] == 0.47
    row["books"]["1"]["yes_ask"] = 0.99
    assert paper.simulate(row, 0.9, "adverse", rate)["status"] == "missed"


def test_day_blocks_and_insufficient_evidence():
    rows = [dict(day="a", y=1, pred=dict(C=0.0, D=1.0))] * 9 + [
        dict(day="b", y=0, pred=dict(C=0.0, D=1.0))
    ]
    result = study.paired(rows)
    assert result["interval"] == [-1, 1] and result["verdict"] == "inconclusive"
    assert result["d_minus_c"] == -0.8
    assert study.paired(rows[:9])["interval"] is None
    assert not study.forecast([])
    assert study.metrics([], "D")["brier"] is None


def test_fit_and_calibration_never_read_test_outcomes():
    rows = []
    for phase in ("train", "calibrate", "test"):
        for i in range(4):
            rows.append(
                dict(
                    phase=phase,
                    mid=0.2 + 0.1 * i,
                    btc=0.4 + 0.12 * i,
                    gap=0.02 * i,
                    y=i % 2,
                    reason=None,
                )
            )
    assert study.forecast(rows)
    before = [r["pred"] for r in rows[-4:]]
    for row in rows[-4:]:
        row["y"] = None
    assert study.forecast(rows)
    assert [r["pred"] for r in rows[-4:]] == before
    for row in rows[:4]:
        row["y"] = 0
    assert not study.forecast(rows)


def test_exclusions_and_reporting(tmp_path):
    lock, paths, file = fixture(tmp_path)
    payload = json.loads(file.read_text())
    payload["rows"][0]["received"] = DATES[1].isoformat()
    payload["rows"][4]["received"] = DATES[2].isoformat()
    file.write_text(json.dumps(payload))
    result = study.evaluate(lock, study.digest(lock), paths, file, DATES[-1])
    primary = result["bands"]["300"]
    assert primary["phase_counts"]["train"]["settled"] == 3
    assert primary["phase_counts"]["calibrate"]["settled"] == 3
    assert primary["matched_coverage"] == 7 / 192
    assert primary["missing_input_rate"] == 184 / 192
    assert all(
        r["available_at"] == DATES[-1].isoformat() for r in result["comparisons"]
    )
    assert all(
        r["brier"] is None for r in result["comparisons"] if r["basis"] == "early exit"
    )
    assert primary["metrics"]["C"]["calibration_error"] >= 0


def test_locked_cli(tmp_path, monkeypatch, capsys):
    import sys

    _, paths, file = fixture(tmp_path)
    fees = tmp_path / "fees.json"
    fees.write_text(json.dumps(FEES))
    lock = tmp_path / "lock.json"
    args = [
        "validation",
        "register",
        str(lock),
        "--source",
        "fixture",
        "--fees",
        str(fees),
        "--dates",
        *[t.isoformat() for t in DATES],
    ]
    monkeypatch.setattr(sys, "argv", args)
    study.main()
    pin = capsys.readouterr().out.strip()
    with pytest.raises(FileExistsError):
        study.main()
    monkeypatch.setattr(
        sys,
        "argv",
        [
            "validation",
            "score",
            str(lock),
            "--pin",
            pin,
            "--labels",
            str(file),
            "--journals",
            *map(str, paths),
        ],
    )
    study.main()
    first = capsys.readouterr().out
    study.main()
    assert first == capsys.readouterr().out
    assert json.loads(first)["registration_sha256"] == pin
