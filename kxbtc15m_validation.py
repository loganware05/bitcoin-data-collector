"""Register and score an offline, chronological BTC15 paper comparison."""

import argparse
from collections import Counter, defaultdict
from contextlib import closing
from datetime import UTC, datetime, timedelta
import hashlib
from itertools import groupby
import json
import math
from pathlib import Path
import platform

import numpy as np
import sklearn
from sklearn.linear_model import LogisticRegression
from threadpoolctl import threadpool_limits

import kxbtc15m_paper_eval as paper
from kxbtc15m_indicators import Window, divergence, realized
from kxbtc15m_quotes import MAX_AGE, positive, snapshot, utc
from kxbtc15m_research import Journal, SPAN, STEP, slot

SECOND = timedelta(seconds=1)
CHECKPOINTS = (300, 600, 180, 45)
MODELS = "ABCD"
FILES = (
    "kxbtc15m_validation",
    "kxbtc15m_paper_eval",
    "kxbtc15m_indicators",
    "kxbtc15m_research",
    "kxbtc15m_quotes",
    "kxbtc15m_index_provider",
    "kxbtc15m_settlement_model",
    "signal_engine",
)
POLICY = dict(
    schema="btc15.lock.v1",
    hypothesis="D minus C Brier < 0 at 300s",
    checkpoints=list(CHECKPOINTS),
    models=["A-v1 midpoint", "B-v1 BTC", "C-v1 A+B", "D-v1 A+B+gap60 fraction"],
    estimator="L2 logistic C=1, intervening sigmoid C=1",
    bootstrap_days=2000,
    seed=6301,
    features="btc15-indicators-v1",
    max_age_s=30,
    max_skew_s=5,
    quote_horizon_s=60,
    execution="five full contracts, positive signal net, first fresh book within 5s, no fallback",
    scenarios={k: list(v) for k, v in paper.SCENARIOS.items()},
    exploratory=[
        "diagnostic checkpoints",
        "next quote",
        "early exit",
        "paper scenarios",
        "stability strata",
    ],
)


def digest(obj):
    return hashlib.sha256(
        json.dumps(obj, sort_keys=True, allow_nan=False, separators=(",", ":")).encode()
    ).hexdigest()


def file_hash(path):
    with path.open("rb") as stream:
        return hashlib.file_digest(stream, "sha256").hexdigest()


def register(dates, source, fees, now):
    times = [utc(t) for t in dates]
    if (
        len(times) != 5
        or times != sorted(set(times))
        or any(t != t.replace(hour=0, minute=0, second=0, microsecond=0) for t in times)
    ):
        raise ValueError("five ordered UTC midnights required")
    if source not in ("fixture", "journal") or (
        source == "journal" and now >= times[0]
    ):
        raise ValueError("register before first contract")
    if (
        not isinstance(fees, dict)
        or not isinstance(fees.get("events", {}), dict)
        or (source == "journal" and not fees.get("events"))
    ):
        raise ValueError("fee terms")
    for ticker in fees.get("events", {}):
        if not ticker.startswith("KXBTC15M-") or paper.multiplier(fees, ticker) is None:
            raise ValueError("unsupported fee terms")
    return dict(
        policy=POLICY,
        dates=[t.isoformat() for t in times],
        source=source,
        fees=fees,
        registered=now.isoformat(),
        code={
            name: file_hash(Path(__file__).with_name(name + ".py")) for name in FILES
        },
        runtime=[platform.python_version(), np.__version__, sklearn.__version__],
    )


def quote(window, t):
    book = window.book
    if not book.source or not window.market:
        return None
    levels = {
        s + "_dollars": [[p, q] for p, q in bids.items()]
        for s, bids in book.levels.items()
    }
    try:
        return snapshot(
            dict(**window.market, quote_time=book.source, orderbook_fp=levels),
            window.market["ticker"],
            book.received,
            t,
        )
    except ValueError:
        return None


def checkpoints(op, events):
    """One forward pass over a contract. Never reprice a selected signal."""
    close = op + STEP
    cuts = {s: close - s * SECOND for s in CHECKPOINTS}
    rows = {
        s: dict(
            open=op.isoformat(),
            day=op.date().isoformat(),
            cutoff=cut.isoformat(),
            seconds=s,
            reason="missing",
            books={},
            y=None,
        )
        for s, cut in cuts.items()
    }
    w = Window()
    history = []
    identities = {s: set() for s in cuts}
    for t, kind, data in events:
        w.add(t, kind, data)
        if kind == "discover":
            for s, cut in cuts.items():
                if t <= cut:
                    identities[s].add(
                        (
                            data["ticker"],
                            data["close_time"],
                            data["target_usd"],
                            data["comparator"],
                        )
                    )
        for s, cut in cuts.items():
            if (
                t <= cut
                and rows[s]["reason"] is None
                and rows[s]["session"] != w.session
            ):
                rows[s]["reason"] = "interrupted"
        if (
            kind not in ("index", "snapshot", "delta")
            or not w.market
            or data.get("ticker") != w.market["ticker"]
        ):
            continue
        for s, cut in cuts.items():
            row = rows[s]
            lag = (t - cut).total_seconds()
            if lag > 0:
                if (
                    kind != "index"
                    and row["reason"] is None
                    and w.session == row["session"]
                ):
                    for delay in (1, 3, 60):
                        key = str(delay)
                        if delay <= lag <= delay + 5 and key not in row["books"]:
                            book = quote(w, t)
                            if book and utc(book["observed"]) >= cut:
                                row["books"][key] = book
                continue
            if not -120 <= lag <= 0:
                continue
            point = w.endpoint(t)
            if lag <= -60:
                history.append((s, t, point))
            if lag < -30:
                continue
            if point.get("error"):
                if row["reason"] is not None:
                    row["reason"] = point["error"]
                continue
            if any(
                cut - utc(point[k]) > MAX_AGE for k in ("index_source", "book_source")
            ):
                continue
            prior = t - 60 * SECOND
            old = next(
                (
                    p
                    for band, when, p in reversed(history)
                    if band == s and when <= prior
                ),
                None,
            )
            reason = "missing_history"
            if (
                old
                and not old.get("error")
                and all(
                    prior - utc(old[k]) <= MAX_AGE
                    for k in ("index_source", "book_source")
                )
            ):
                gap = divergence(old, point, t)
                reason = gap["reason"]
            if reason:
                if row["reason"] is not None:
                    row["reason"] = reason
                continue
            try:
                vol = realized(w.history, utc(point["index_source"]))[0]
            except ValueError:
                vol = None
            row.update(
                prior_selected=old["at"],
                book_lookback_s=gap["book_lookback_s"],
                index_lookback_s=gap["index_lookback_s"],
                index_source=point["index_source"],
                index_usd=point["index_usd"],
                skew_s=point["skew_s"],
                reason=None,
                ticker=point["ticker"],
                target=point["target_usd"],
                session=w.session,
                selected=t.isoformat(),
                signal=quote(w, t),
                mid=point["midpoint"],
                btc=point["probability"],
                gap=gap["value"] / 100,
                vol=vol,
                spread=point["spread"],
                index_received=point["index_received"],
            )
    for s, row in rows.items():
        if len(identities[s]) > 1:
            row["reason"] = "ambiguous_contract"
    return rows


def label(row, labels, deadline):
    close = utc(row["open"]) + STEP
    results = set()
    for item in labels.get(row["ticker"], []):
        if (
            item.get("status") != "finalized"
            or item.get("settlement_index_source") != "kalshi_api"
        ):
            continue
        try:
            received = utc(item.get("received"))
            if received >= deadline:
                continue
            if (
                not close <= utc(item.get("finalized_at")) <= received
                or utc(item.get("timestamp")) != close
                or positive(item.get("target_price")) != positive(row["target"])
                or item.get("kalshi_result") not in ("yes", "no")
            ):
                return None, "conflicting"
            result = int(item["kalshi_result"] == "yes")
            if item.get("outcome_up", result) != result:
                return None, "conflicting"
            results.add(result)
        except (ValueError, TypeError, OverflowError):
            continue
    if len(results) > 1:
        return None, "conflicting"
    return (results.pop(), "settled") if results else (None, "pending")


def forecast(rows):
    groups = {
        phase: [
            r
            for r in rows
            if not r["reason"]
            and r["phase"] == phase
            and (phase == "test" or r["y"] is not None)
        ]
        for phase in ("train", "calibrate", "test")
    }
    train, cal, test = groups.values()
    if not test or any(len({r["y"] for r in part}) != 2 for part in (train, cal)):
        return False
    for r in test:
        r["pred"] = {"A": r["mid"], "B": r["btc"]}
    for model, cols in [("C", ("mid", "btc")), ("D", ("mid", "btc", "gap"))]:

        def matrix(part):
            return [[r[k] for k in cols] for r in part]

        fit = LogisticRegression(C=1, max_iter=1000).fit(
            matrix(train), [r["y"] for r in train]
        )

        def logits(part):
            return fit.decision_function(matrix(part)).reshape(-1, 1)

        sigmoid = LogisticRegression(C=1, max_iter=1000).fit(
            logits(cal), [r["y"] for r in cal]
        )
        for r, p in zip(test, sigmoid.predict_proba(logits(test))[:, 1]):
            r["pred"][model] = float(p)
    return True


def metrics(rows, key):
    bins = defaultdict(list)
    loss = []
    squared = []
    for r in rows:
        p, y = r["pred"][key], r["y"]
        bins[min(9, int(p * 10))].append((p, y))
        squared.append((p - y) ** 2)
        loss.append(-math.log(max(1e-15, p if y else 1 - p)))
    n = len(rows)
    return dict(
        n=n,
        brier=sum(squared) / n if n else None,
        log_loss=sum(loss) / n if n else None,
        calibration_error=(
            sum(abs(sum(p - y for p, y in v)) for v in bins.values()) / n if n else None
        ),
        bins=[
            dict(
                decile=k,
                n=len(v),
                forecast=sum(p for p, _ in v) / len(v),
                observed=sum(y for _, y in v) / len(v),
            )
            for k, v in sorted(bins.items())
        ],
    )


def paired(rows):
    days = defaultdict(list)
    for r in rows:
        days[r["day"]].append(
            (r["pred"]["D"] - r["y"]) ** 2 - (r["pred"]["C"] - r["y"]) ** 2
        )
    estimate = sum(map(sum, days.values())) / len(rows) if rows else None
    interval = None
    if len(days) > 1:
        blocks = np.array([(sum(v), len(v)) for v in days.values()])
        rng = np.random.default_rng(POLICY["seed"])
        draws = []
        for _ in range(POLICY["bootstrap_days"]):
            total, n = blocks[rng.integers(len(days), size=len(days))].sum(axis=0)
            draws.append(total / n)
        interval = np.quantile(draws, [0.025, 0.975]).tolist()
    verdict = "inconclusive"
    if interval and interval[1] < 0:
        verdict = "favors_D"
    elif interval and interval[0] > 0:
        verdict = "favors_C"
    return dict(
        n=len(rows),
        days=len(days),
        d_minus_c=estimate,
        interval=interval,
        verdict=verdict,
    )


def stability(rows):
    groups = defaultdict(list)
    for r in rows:
        for key in (
            r["day"],
            "spread_le_4c" if r["spread"] <= 0.04 else "spread_gt_4c",
            (
                "vol_missing"
                if r["vol"] is None
                else "vol_le_55" if r["vol"] <= 0.55 else "vol_gt_55"
            ),
        ):
            groups[key].append(r)
    return {
        key: dict(
            n=len(part),
            d_minus_c=metrics(part, "D")["brier"] - metrics(part, "C")["brier"],
        )
        for key, part in groups.items()
    }


def score_band(rows, fees):
    fitted = forecast(rows)
    test = [r for r in rows if r["phase"] == "test"]
    predicted = [r for r in test if "pred" in r]
    matched = [r for r in predicted if r["y"] is not None]
    phases = {}
    for phase, group in groupby(rows, lambda r: r["phase"]):
        scheduled = list(group)
        phases[phase] = dict(
            scheduled=len(scheduled),
            eligible=sum(not r["reason"] for r in scheduled),
            settled=sum(r["y"] is not None for r in scheduled),
        )
    result = dict(
        scheduled=len(test),
        fitted=fitted,
        eligible=sum(not r["reason"] for r in test),
        phase_counts=phases,
        matched_coverage=len(matched) / len(test),
        missing_input_rate=sum(bool(r["reason"]) for r in test) / len(test),
        exclusions=dict(Counter(r["reason"] for r in test if r["reason"])),
        labels=dict(Counter(r["label"] for r in test if "label" in r)),
        metrics={m: metrics(matched, m) for m in MODELS},
        paired=paired(matched),
        stability=stability(matched),
    )
    next_rows = [r for r in predicted if "60" in r["books"]]
    result["next_quote"] = dict(
        n=len(next_rows),
        rmse={
            m: (
                math.sqrt(
                    sum(
                        (
                            r["pred"][m]
                            - (
                                r["books"]["60"]["yes_bid"]
                                + r["books"]["60"]["yes_ask"]
                            )
                            / 2
                        )
                        ** 2
                        for r in next_rows
                    )
                    / len(next_rows)
                )
                if next_rows
                else None
            )
            for m in MODELS
        },
    )
    if rows[0]["seconds"] == 300:
        for r in predicted:
            rate = paper.multiplier(fees, r["ticker"])
            r["paper"] = {
                scenario: {
                    m: paper.simulate(r, r["pred"][m], scenario, rate) for m in MODELS
                }
                for scenario in paper.SCENARIOS
            }
        result["paper"] = {
            scenario: {
                m: paper.summary(
                    [r["paper"][scenario][m] for r in predicted], len(test)
                )
                for m in MODELS
            }
            for scenario in paper.SCENARIOS
        }
    return result


def comparisons(results, asof):
    """Optional PR 5 rows. Only settlement forecasts carry Brier scores."""
    records = []
    for checkpoint, band in (
        ("600", "10–15"),
        ("300", "5–10"),
        ("180", "1–5"),
        ("45", "0–1"),
    ):
        report = results[checkpoint]
        for model, metrics_row in report["metrics"].items():
            pnl = report.get("paper", {}).get("base", {}).get(model, {})
            interval = report["paired"]["interval"] if model == "D" else None
            for basis in ("settlement", "early_exit") if pnl else ("settlement",):
                execution = pnl.get(basis, {})
                forecast_only = basis == "settlement"
                count = metrics_row["n"] if forecast_only else execution["closed"]
                records.append(
                    dict(
                        available_at=asof.isoformat(),
                        model=model + "-v1",
                        minutes=band,
                        basis=basis.replace("_", " ") if count else "pending",
                        contracts=count,
                        missing=report["missing_input_rate"],
                        brier=metrics_row["brier"] if forecast_only else None,
                        calibration=(
                            metrics_row["calibration_error"] if forecast_only else None
                        ),
                        net=execution.get("closed_net"),
                        drawdown=execution.get("drawdown"),
                        low=interval[0] if interval and forecast_only else None,
                        high=interval[1] if interval and forecast_only else None,
                    )
                )
    return records


def evaluate(lock, pin, paths, label_file, now):
    if digest(lock) != pin or lock != register(
        lock["dates"], lock["source"], lock["fees"], utc(lock["registered"])
    ):
        raise ValueError("registration, scoring code or runtime changed")
    start, cal, test, end, asof = map(utc, lock["dates"])
    live = lock["source"] == "journal"
    if live and now < asof:
        raise ValueError("scoring cutoff not reached")
    inputs = {}
    windows = {}
    for path in paths:
        if any(Path(str(path) + suffix).exists() for suffix in ("-wal", "-journal")):
            raise ValueError("use a closed, checkpointed database")
        initial = file_hash(path)
        with closing(Journal(path)) as j:
            if j.meta["live"] is not live or j.meta["run_id"] in inputs:
                raise ValueError("wrong provenance or duplicate run")
            inputs[j.meta["run_id"]] = dict(
                sha256=initial, commit=j.meta["sha"], config=j.meta["config_hash"]
            )
            for op, events in groupby(j.events(end), lambda event: slot(event[0])):
                if not start <= op < end or not j.start <= op < j.start + SPAN:
                    continue
                if op in windows:
                    raise ValueError("overlapping journals")
                windows[op] = checkpoints(op, events)
        if file_hash(path) != initial:
            raise ValueError("journal changed")
    payload = label_file.read_bytes()
    labels = defaultdict(list)
    label_data = json.loads(payload)
    if label_data.get("source") != lock["source"]:
        raise ValueError("wrong label provenance")
    for item in label_data["rows"]:
        labels[item["contract_ticker"]].append(item)
    bands = {s: [] for s in CHECKPOINTS}
    op = start
    tickers = {}
    while op < end:
        phase, deadline = (
            ("train", cal)
            if op < cal
            else ("calibrate", test) if op < test else ("test", asof)
        )
        cohort = windows.get(op) or checkpoints(op, ())
        for s, row in cohort.items():
            row["phase"] = phase
            if row["reason"] is None:
                if tickers.setdefault(row["ticker"], op) != op:
                    raise ValueError("ticker reused across windows")
                row["y"], row["label"] = label(row, labels, deadline)
            bands[s].append(row)
        op += STEP
    with threadpool_limits(limits=1):
        results = {str(s): score_band(rows, lock["fees"]) for s, rows in bands.items()}
    eligible = [r for r in bands[300] if r["reason"] is None]
    days = len({r["day"] for r in eligible})
    settled = sum(r["y"] is not None for r in eligible)
    primary = results["300"]
    floor = live and days >= 14 and settled >= 50
    return dict(
        schema="btc15.validation.v1",
        registration_sha256=pin,
        inputs=inputs,
        labels_sha256=hashlib.sha256(payload).hexdigest(),
        source=lock["source"],
        registered_dates=lock["dates"],
        gates=dict(
            verified_days=days if live else 0,
            settled_labels=settled if live else 0,
            dual_floor_met=floor,
            other_project_diagnostics="separate_review_required",
        ),
        primary="300",
        bands=results,
        comparisons=comparisons(results, asof),
        rows={str(s): rows for s, rows in bands.items()},
        conclusion=(
            "fixture_only"
            if not live
            else "insufficient_evidence" if not floor else primary["paired"]["verdict"]
        ),
        strategy_change=False,
        approved_for_execution=False,
        live_money="DENIED",
    )


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    commands = parser.add_subparsers(dest="command", required=True)
    freeze = commands.add_parser("register")
    freeze.add_argument("file", type=Path)
    freeze.add_argument("--dates", nargs=5, required=True, metavar="UTC")
    freeze.add_argument("--source", choices=("journal", "fixture"), required=True)
    freeze.add_argument("--fees", type=Path, required=True)
    score = commands.add_parser("score")
    score.add_argument("file", type=Path)
    score.add_argument("--pin", required=True)
    score.add_argument("--labels", type=Path, required=True)
    score.add_argument("--journals", type=Path, nargs="+", required=True)
    args = parser.parse_args()
    now = datetime.now(UTC)
    if args.command == "register":
        lock = register(args.dates, args.source, json.loads(args.fees.read_text()), now)
        with args.file.open("x") as out:
            json.dump(lock, out, sort_keys=True, indent=2, allow_nan=False)
        print(digest(lock))
    else:
        result = evaluate(
            json.loads(args.file.read_text()), args.pin, args.journals, args.labels, now
        )
        print(json.dumps(result, sort_keys=True, allow_nan=False))


if __name__ == "__main__":
    main()
