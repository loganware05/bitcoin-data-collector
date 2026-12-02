"""Offline frozen KXBTC15M study. Run with INPUT_DIR OUTPUT_DIR."""

import gzip
import hashlib
import json
import subprocess
import sys
from pathlib import Path

import numpy as np
import pandas as pd
from sklearn.linear_model import LinearRegression

from kxbtc15m_replay import pnl, replay

CUTOFF = pd.Timestamp("2026-12-02", tz="UTC")
QUOTES = ["yes_bid", "yes_ask", "no_bid", "no_ask"]
ROOT = Path(__file__).resolve().parents[2]


def sha(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def load(source):
    digest = hashlib.sha256()
    decisions = []
    count = 0
    with gzip.open(source / "ticks.gz", "rt") as stream:
        for line in stream:
            name, checksum, tick = json.loads(line)
            digest.update(f"{checksum}  {name}\n".encode())
            count += 1
            decisions.extend(tick.get("decisions") or [])
    frame = pd.DataFrame(decisions)
    frame["time"] = pd.to_datetime(
        frame.timestamp, utc=True, format="mixed", errors="coerce"
    )
    frame["close"] = pd.to_datetime(
        frame.close_time_utc, utc=True, format="mixed", errors="coerce"
    )
    frame["open"] = pd.to_datetime(
        frame.open_time_utc, utc=True, format="mixed", errors="coerce"
    )
    frame = frame[
        (frame.time >= frame.open)
        & (frame.time < frame.close)
        & (frame.close <= CUTOFF)
    ]
    keys = ["contract_ticker", "time"]
    duplicates = frame.duplicated(keys).sum()
    frame = frame.sort_values("time").drop_duplicates(keys)
    frame["day"] = frame.open.dt.floor("D")
    frame["ts"] = (frame.time - pd.Timestamp("1970-01-01", tz="UTC")).dt.total_seconds()
    frame["tte"] = (frame.close - frame.time).dt.total_seconds()
    frame["distance"] = frame.settlement_index - frame.target_price
    frame["mid"] = (frame.yes_bid + frame.yes_ask) / 2
    return frame, dict(
        files=count,
        manifest_sha256=digest.hexdigest(),
        duplicates=int(duplicates),
        sources=frame.settlement_index_source.value_counts().to_dict(),
    )


def features(group):
    g = group.copy()
    t = g.ts.to_numpy()
    x = g.settlement_index.to_numpy()
    for horizon in (30, 60):
        idx = np.maximum(0, np.searchsorted(t, t - horizon, side="right") - 1)
        delta = t - t[idx]
        valid = (delta >= horizon) & (delta <= horizon + 25)
        g[f"v{horizon}"] = np.where(valid, (x - x[idx]) / np.maximum(delta, 1), np.nan)
    g["future"] = (
        g.mid.shift(-1).sub(g.mid).where(g.ts.shift(-1).sub(g.ts).between(1, 30))
    )
    g["vol"] = (
        g.set_index("time")
        .settlement_index.diff()
        .rolling("60s", min_periods=3)
        .std()
        .to_numpy()
    )
    return g


def prevalence(frame, columns):
    sample = frame.assign(even=frame.mid.between(0.45, 0.55))
    market = sample.groupby(columns + ["day", "contract_ticker"], observed=True)[
        ["even", "yes_bid", "yes_ask"]
    ].mean()
    rng = np.random.default_rng(37)
    out = []
    for key, g in market.groupby(level=columns, observed=True):
        day = g.even.groupby(level="day").agg(["sum", "count"]).to_numpy()
        draws = day[rng.integers(len(day), size=(500, len(day)))].sum(axis=1)
        out.append(
            dict(
                group=str(key),
                markets=len(g),
                fraction=g.even.mean(),
                yes_bid=g.yes_bid.mean(),
                yes_ask=g.yes_ask.mean(),
                day_ci=np.quantile(draws[:, 0] / draws[:, 1], [0.025, 0.975]).tolist(),
            )
        )
    return out


def prediction(rows, split, baseline, extra):
    rows = rows.dropna(subset=baseline + extra + ["future"])
    train, hold = rows[rows.day < split], rows[rows.day >= split]
    if min(len(train), len(hold)) < 3:
        return {"insufficient": True}
    weights = 1 / train.groupby("contract_ticker").future.transform("size")
    result = dict(train=len(train), holdout=len(hold))
    for name, cols in [("baseline", baseline), ("velocity", baseline + extra)]:
        fit = LinearRegression().fit(train[cols], train.future, sample_weight=weights)
        err = (hold.future - fit.predict(hold[cols])) ** 2
        result[name + "_rmse"] = float(
            np.sqrt(err.groupby(hold.contract_ticker).mean().mean())
        )
    return result


def performance(groups, total, rule, **kwargs):
    runs = [replay(list(g.itertuples()), rule, **kwargs) for g in groups]
    states = pd.Series([s for s, p in runs]).value_counts().to_dict()
    profits = np.array([p for s, p in runs if s == "closed"])
    hits = int(sum(profits >= 1))
    missing = total - len(groups)
    unknown = missing + states.get("missed_exit", 0)
    trades = len(profits) + states.get("missed_exit", 0)
    curve = np.r_[0, profits.cumsum()]
    return dict(
        windows=total,
        missing=missing,
        states=states,
        hits=hits,
        all_window_rate=hits / total,
        upper=(hits + unknown) / total,
        traded_rate=hits / trades if trades else None,
        realized_sum=profits.sum(),
        conservative_net_with_unclosed=profits.sum()
        - states.get("missed_exit", 0) * kwargs.get("size", 5) * 1.02,
        realized_per_scheduled=profits.sum() / total,
        losses=int(sum(profits < 0)),
        worst=profits.min() if len(profits) else None,
        realized_drawdown=float(max(np.maximum.accumulate(curve) - curve)),
    )


def phase(frame, source, output, split):
    labels = pd.DataFrame(json.loads((source / "labels.json").read_text())["rows"])
    outcomes = labels.groupby("contract_ticker").outcome_up.agg(["min", "max"])
    labels = outcomes[outcomes["min"] == outcomes["max"]]["min"]
    joined = frame.join(labels.rename("up"), on="contract_ticker").dropna(subset=["up"])
    answer = {
        "label_file_sha256": sha(source / "labels.json"),
        "joined_contracts": joined.contract_ticker.nunique(),
    }
    for name, g in [
        ("all", joined),
        ("verified", joined[joined.counts_as_edge_evidence.eq(True)]),
    ]:
        actionable = g[g.recommendation.isin(["BUY YES", "BUY NO"])].copy()
        # Replicate November's diagnostic series of +1/-1 by recommendation tick.
        # Multiple ticks may settle on one outcome; this run cannot establish edge.
        wins = actionable.up.eq(actionable.recommendation.eq("BUY YES"))
        binary_path = output / (name + "_binary.csv")
        (2 * wins.astype(int) - 1).rename("return").to_csv(binary_path, index=False)
        subprocess.run(
            [
                sys.executable,
                str(ROOT / "scripts/execution-gate/phase_a_cpcv_dsr.py"),
                "--returns",
                str(binary_path),
                "--data-class",
                "non_fixture_market",
                "--out",
                str(output / (name + "_binary_phase.json")),
            ],
            check=True,
        )
        active = (
            actionable.dropna(subset=["fee_per_contract"])
            .drop_duplicates("contract_ticker")
            .copy()
        )
        ask = active.yes_ask.where(active.recommendation.eq("BUY YES"), active.no_ask)
        win = active.up.eq(active.recommendation.eq("BUY YES"))
        active["return"] = (
            win.astype(float) - ask - active.fee_per_contract
        ) / ask.where(ask.gt(0))
        path = output / (name + "_returns.csv")
        active[["contract_ticker", "timestamp", "return"]].dropna().to_csv(
            path, index=False
        )
        report = output / (name + "_phase.json")
        subprocess.run(
            [
                sys.executable,
                str(ROOT / "scripts/execution-gate/phase_a_cpcv_dsr.py"),
                "--returns",
                str(path),
                "--data-class",
                "non_fixture_market",
                "--out",
                str(report),
            ],
            check=True,
        )
        metrics = json.loads(report.read_text())
        cal = g[g.day >= split].dropna(subset=["model_probability_up"])
        cal = cal.assign(
            error=cal.model_probability_up - cal.up.astype(float),
            probability_bin=pd.cut(
                cal.model_probability_up,
                [0, 0.2, 0.4, 0.6, 0.8, 1],
                include_lowest=True,
            ),
        )
        bins = cal.groupby(["probability_bin", "contract_ticker"], observed=True).agg(
            predicted=("model_probability_up", "mean"), observed=("up", "mean")
        )
        bins.groupby(level="probability_bin", observed=True).mean().to_csv(
            output / (name + "_calibration.csv")
        )
        answer[name] = dict(
            n=metrics["n_obs"],
            labeled_rows=len(g),
            labeled_contracts=g.contract_ticker.nunique(),
            complete_entry_quotes=int(active["return"].notna().sum()),
            passed=metrics["phase_a_pass"],
            calibration_brier=((cal.model_probability_up - cal.up.astype(float)) ** 2)
            .groupby(cal.contract_ticker)
            .mean()
            .mean(),
            labeled_days=g.day.nunique(),
            mean_return=active["return"].mean(),
        )
    return answer


def signed_correlations(frame):
    observations = []
    for _, g in frame.groupby("contract_ticker"):
        if g.distance.nunique() > 1 and g.mid.nunique() > 1:
            observations.append((g.day.iloc[0], g.distance.rank().corr(g.mid.rank())))
    by_day = (
        pd.DataFrame(observations, columns=["day", "rho"])
        .groupby("day")
        .rho.agg(["sum", "count"])
    )
    rng = np.random.default_rng(37)
    draws = by_day.to_numpy()[rng.integers(len(by_day), size=(1000, len(by_day)))].sum(
        axis=1
    )
    return dict(
        markets=len(observations),
        mean=by_day["sum"].sum() / by_day["count"].sum(),
        day_ci=np.quantile(draws[:, 0] / draws[:, 1], [0.025, 0.975]).tolist(),
    )


def rollover(frame, split):
    last = frame[frame.tte <= 60].groupby("contract_ticker").tail(1)
    first = (
        frame[(frame.time - frame.open).dt.total_seconds() <= 60]
        .groupby("contract_ticker")
        .head(1)
    )
    paired = first.merge(
        last[["close", "distance", "v30", "v60", "day", "time"]],
        left_on="open",
        right_on="close",
        suffixes=("", "_prev"),
        validate="one_to_one",
    )
    paired = paired[(paired.time - paired.time_prev).dt.total_seconds() <= 60]
    paired = paired[(paired.day >= split) == (paired.day_prev >= split)]
    return dict(
        pairs=len(paired),
        observed_markets=frame.contract_ticker.nunique(),
        next_opening_tick_change=prediction(
            paired,
            split,
            ["distance", "distance_prev", "tte", "mid"],
            ["v30_prev", "v60_prev"],
        ),
    )


def compare_archive(source, frame):
    summaries = [
        json.loads(p.read_text())
        for p in sorted((source / "v7").glob("summary_*.json"))
    ]
    archive = {s["ticker"]: s for s in summaries}
    groups = [g for ticker, g in frame.groupby("contract_ticker") if ticker in archive]
    common = [archive[g.contract_ticker.iloc[0]] for g in groups]
    trades = [t for s in common for t in s["trades"]]
    profits = [
        pnl(t["entry_ask"], t["exit_bid"])
        for t in trades
        if t.get("exit_bid") is not None
    ]
    spot_pairs = []
    for g in groups:
        path = source / "v7" / ("ticks_" + g.contract_ticker.iloc[0] + ".jsonl")
        spot = pd.read_json(path, lines=True)
        spot["time"] = pd.to_datetime(spot.ts, utc=True, format="mixed").astype(
            g.time.dtype
        )
        sync = pd.merge_asof(
            g.sort_values("time"),
            spot[["time", "spot_cb"]].sort_values("time"),
            on="time",
            direction="backward",
            tolerance=pd.Timedelta(seconds=10),
        )
        spot_pairs.extend((sync.spot_cb - sync.settlement_index).dropna())
    return dict(
        method_sha256=sha(source / "method.json"),
        archive_inputs={
            p.name: sha(p) for p in sorted((source / "v7").glob("*.json*"))
        },
        completed=len(summaries),
        common=len(common),
        trades=len(trades),
        net_hits=sum(p >= 1 for p in profits),
        realized_sum=sum(profits),
        synchronized_samples=len(spot_pairs),
        median_spot_minus_index=float(np.median(spot_pairs)) if spot_pairs else None,
        comparative=(
            {r: performance(groups, len(groups), r) for r in ["distance", "velocity"]}
            if groups
            else {}
        ),
    )


def study(source, output):
    output.mkdir(parents=True, exist_ok=True)
    raw, audit = load(source)
    verified = raw[raw.counts_as_edge_evidence.eq(True)].dropna(
        subset=QUOTES + ["distance"]
    )
    for side in ["yes", "no"]:
        bid, ask = verified[side + "_bid"], verified[side + "_ask"]
        verified = verified[bid.between(0, 1) & ask.between(0, 1) & (bid <= ask)]
    frame = pd.concat(
        [features(g) for _, g in verified.groupby("contract_ticker")]
    ).sort_values("time")
    days = pd.date_range(frame.day.min(), CUTOFF, inclusive="left", freq="D")
    split = days[int(0.7 * len(days))]
    if frame.groupby("open").contract_ticker.nunique().max() != 1:
        raise ValueError("Multiple contracts in one scheduled window")
    gap = frame.groupby("contract_ticker").ts.diff()
    coverage = frame.groupby(["open", "contract_ticker"]).agg(
        samples=("time", "size"), first=("time", "min"), last=("time", "max")
    )
    coverage.reset_index().assign(
        open_et=lambda x: x.open.dt.tz_convert("America/New_York")
    ).to_csv(output / "coverage.csv", index=False)
    audit.update(
        split=str(split),
        verified_rows=len(frame),
        observed_verified_days=frame.day.nunique(),
        no_usable_book_or_index=int(
            raw.counts_as_edge_evidence.eq(True).sum() - len(frame)
        ),
        valid_depth_fields=[x for x in raw.columns if "size" in x or "depth" in x],
        settlement_label_export=json.loads((source / "labels.json").read_text())[
            "created_at"
        ],
        markets=len(coverage),
        median_gap_s=gap.median(),
        gaps_over_30=int((gap > 30).sum()),
        observed_fee=frame.fee_per_contract.value_counts().to_dict(),
    )
    assert set(frame.fee_per_contract.dropna()) == {
        0.02
    }, "Revisit replay fee assumption"
    hold = frame[frame.day >= split].copy()
    total = int((CUTOFF - split) / pd.Timedelta(minutes=15))
    groups = [g for _, g in hold.groupby("open", sort=True)]
    hold["period"] = pd.cut(
        hold.tte, [0, 60, 300, 1000], labels=["final minute", "1–5 min", "over 5 min"]
    )
    median_vol = frame.loc[frame.day < split, "vol"].median()
    hold["volatility"] = np.where(hold.vol <= median_vol, "low", "high")
    hold.loc[hold.vol.isna(), "volatility"] = "unavailable"
    selections = {
        "within20": hold.distance.abs() <= 20,
        "plus20": hold.distance.between(15, 25),
        "minus20": hold.distance.between(-25, -15),
        "wider": hold.distance.abs() > 25,
    }
    bands = pd.concat(
        [hold.loc[mask].assign(band=name) for name, mask in selections.items()]
    )
    report = dict(
        approved_for_execution=False,
        audit=audit,
        phase=phase(raw, source, output, split),
        near_even=prevalence(bands, ["band"]),
        strata=prevalence(bands, ["band", "period", "volatility"]),
        correlation=signed_correlations(hold),
        prediction=prediction(frame, split, ["distance", "tte", "mid"], ["v30", "v60"]),
        final_minute_prediction=prediction(
            frame[frame.tte <= 60], split, ["distance", "tte", "mid"], ["v30", "v60"]
        ),
        rollover=rollover(frame, split),
        v7=compare_archive(source, frame),
        paper={},
    )
    for rule in ["distance", "velocity"]:
        for case, settings in [
            ("base", {}),
            ("stress", dict(delay=2, slip=0.01)),
            ("one_contract", dict(size=1)),
        ]:
            report["paper"][rule + "_" + case] = performance(
                groups, total, rule, **settings
            )
    (output / "results.json").write_text(
        json.dumps(report, indent=2, default=lambda n: n.item(), allow_nan=False) + "\n"
    )


if __name__ == "__main__":
    study(Path(sys.argv[1]), Path(sys.argv[2]))
