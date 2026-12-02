"""Score the preregistered forward cohort after close, using offline inputs only."""

import argparse
import hashlib
import json
import tempfile
from pathlib import Path

import pandas as pd

import kxbtc15m_study as frozen

CONFIG = frozen.ROOT / ".agent/evidence/kxbtc15m-forward/cohort.json"
STEP = pd.Timedelta(minutes=15)
FIELDS = [
    "timestamp",
    "open_time_utc",
    "close_time_utc",
    "contract_ticker",
    "settlement_index",
    "target_price",
    "settlement_index_source",
    "counts_as_edge_evidence",
    "recommendation",
    "fee_per_contract",
    "model_probability_up",
    *frozen.QUOTES,
]


def write_json(path, value):
    path.write_text(
        json.dumps(value, indent=2, allow_nan=False, default=lambda x: x.item()) + "\n"
    )


def normalize(rows, start, end):
    frame = pd.DataFrame(rows).reindex(columns=FIELDS)
    for dest, src in [
        ("time", "timestamp"),
        ("open", "open_time_utc"),
        ("close", "close_time_utc"),
    ]:
        frame[dest] = pd.to_datetime(
            frame[src], format="mixed", errors="coerce", utc=True
        )
    good = (
        (frame.open >= start)
        & (frame.close <= end)
        & (frame.close - frame.open == STEP)
    )
    good &= frame.open.eq(frame.open.dt.floor("15min")) & frame.contract_ticker.notna()
    good &= (frame.time >= frame.open) & (frame.time < frame.close)
    frame = frame[good].sort_values("time").drop_duplicates(["time", "contract_ticker"])
    for col in [
        "settlement_index",
        "target_price",
        "fee_per_contract",
        "model_probability_up",
        *frozen.QUOTES,
    ]:
        frame[col] = pd.to_numeric(frame[col], errors="coerce")
    frame["day"] = frame.open.dt.floor("D")
    frame["ts"] = (frame.time - pd.Timestamp("1970", tz="UTC")).dt.total_seconds()
    frame["tte"] = (frame.close - frame.time).dt.total_seconds()
    frame["distance"] = frame.settlement_index - frame.target_price
    frame["mid"] = (frame.yes_bid + frame.yes_ask) / 2
    return frame


def verified_features(frame):
    good = frame.counts_as_edge_evidence.eq(True) & frame.distance.notna()
    for side in ("yes", "no"):
        bid, ask = frame[side + "_bid"], frame[side + "_ask"]
        good &= bid.between(0, 1) & ask.between(0, 1) & bid.le(ask)
    verified = frame[good]
    if verified.groupby("open").contract_ticker.nunique().gt(1).any():
        raise ValueError("Ambiguous contracts in a window")
    groups = [frozen.features(g) for _, g in verified.groupby("contract_ticker")]
    return pd.concat(groups).sort_values("time") if groups else verified


def collect(roots, start, end):
    rows, manifest = [], {}
    first = start.strftime("kxbtc15m_tick_%Y%m%dT%H%M%SZ.json")
    last = end.strftime("kxbtc15m_tick_%Y%m%dT%H%M%SZ.json")
    if not any(root.is_dir() for root in roots):
        raise FileNotFoundError("No offline collector directory mounted")
    for root in roots:
        for p in sorted(root.glob("kxbtc15m_tick_*.json")):
            if not first <= p.name <= last:
                continue
            data = p.read_bytes()
            checksum = hashlib.sha256(data).hexdigest()
            if p.name in manifest:
                if manifest[p.name] != checksum:
                    raise ValueError(f"Conflicting staged and mounted tick {p.name}")
                continue
            manifest[p.name] = checksum
            rows.extend(json.loads(data).get("decisions") or [])
    return normalize(rows, start, end), manifest


def label_status(raw, labels):
    values = pd.DataFrame(labels.get("rows", [])).reindex(
        columns=["contract_ticker", "outcome_up"]
    )
    values = values.loc[
        values.outcome_up.map(lambda x: isinstance(x, bool)).astype(bool)
    ]
    by_contract = values.groupby("contract_ticker").outcome_up.nunique()
    tickers = set(raw.contract_ticker)
    known = tickers & set(by_contract[by_contract == 1].index)
    return {
        "labeled_contracts": len(known),
        "observed_contracts": len(tickers),
        "missing_contracts": len(tickers - known),
        "complete": bool(tickers) and known == tickers,
    }


def evaluate(config, roots, historical, labels_path, out):
    start, end = map(pd.Timestamp, (config["start"], config["end_exclusive"]))
    if pd.Timestamp.now(tz="UTC") < end:
        raise ValueError(f"Cohort still open until {end}")
    for name, expected in config["source_sha256"].items():
        if frozen.sha(Path(__file__).with_name(name)) != expected:
            raise ValueError(f"Changed frozen source {name}")
    total = int((end - start) / STEP)
    assert total == config["scheduled_windows"]
    raw, manifest = collect(roots, start, end)
    write_json(out / "tick_manifest.json", manifest)
    current = verified_features(raw)
    groups = [g for _, g in current.groupby("open")]
    report = {
        "scheduled": total,
        "observed": len(groups),
        "approved_for_execution": False,
        "config_sha256": frozen.sha(CONFIG),
        "tick_manifest_sha256": frozen.sha(out / "tick_manifest.json"),
        "source_counts": raw.settlement_index_source.value_counts().to_dict(),
        "depth": "No executable size used; fills hypothetical",
        "exchange_quote_age": "Unavailable; stale intervals measured from receipt time",
        "gaps_over_30s": int(current.groupby("open").ts.diff().gt(30).sum()),
        "strategies": {},
    }
    for rule in ["distance", "velocity"]:
        for case, settings in [
            ("base", {}),
            ("stress", dict(delay=2, slip=0.01)),
            ("one_contract", dict(size=1)),
        ]:
            result = frozen.performance(groups, total, rule, **settings)
            result["known_misses"] = (
                total
                - result["hits"]
                - result["missing"]
                - result["states"].get("missed_exit", 0)
            )
            report["strategies"][rule + "_" + case] = result
    if groups:
        history, audit = frozen.load(historical)
        if audit["manifest_sha256"] != config["historical_manifest_sha256"]:
            raise ValueError("Historical input manifest changed")
        # Exclude the previous retrospective holdout from every model fit.
        train = verified_features(
            history[
                history.close
                <= pd.Timestamp(config["historical_training_end_exclusive"])
            ]
        )
        both = pd.concat([train, current]).sort_values("time")
        split = start.floor("D")
        for key, data in [("next_tick", both), ("last_minute", both[both.tte <= 60])]:
            report[key] = frozen.prediction(
                data, split, ["distance", "tte", "mid"], ["v30", "v60"]
            )
        report["rollover"] = frozen.rollover(both, split)
        period = pd.cut(
            current.tte,
            [0, 60, 300, 900],
            labels=["final minute", "1–5 min", "over 5 min"],
        )
        bands = {
            "within20": current.distance.abs() <= 20,
            "minus20": current.distance.between(-25, -15),
            "plus20": current.distance.between(15, 25),
            "wider": current.distance.abs() > 25,
        }
        strata = pd.concat(
            [current.assign(band=k, period=period)[mask] for k, mask in bands.items()]
        )
        report["near_even"] = frozen.prevalence(strata, ["band", "period"])
    label_data = labels_path.read_bytes() if labels_path.is_file() else b'{"rows":[]}'
    (out / "labels.json").write_bytes(label_data)
    labels = json.loads(label_data)
    report["label_coverage"] = label_status(raw, labels)
    report["label_source_present"] = labels_path.is_file()
    report["labels_sha256"] = frozen.sha(out / "labels.json")
    report["observed_utc_dates"] = raw.day.nunique()
    report["phase_a_14_day_floor_met"] = False
    if report["label_coverage"]["labeled_contracts"]:
        # phase() expects nullable numbers in its calibration outputs for sparse samples.
        report["settlement"] = frozen.phase(raw, out, out, start.floor("D"))
        report["settlement"] = json.loads(
            json.dumps(report["settlement"], default=lambda v: v.item()),
            parse_constant=lambda _: None,
        )
    write_json(out / "results.json", report)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--ticks", type=Path, action="append", required=True)
    parser.add_argument("--labels", type=Path, required=True)
    parser.add_argument("--history", type=Path, required=True)
    parser.add_argument("--out", type=Path, required=True)
    args = parser.parse_args()
    if args.out.exists():
        parser.error("Output exists; choose a new snapshot directory")
    args.out.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(dir=args.out.parent) as tmp:
        stage = Path(tmp) / "packet"
        stage.mkdir()
        evaluate(
            json.loads(CONFIG.read_text()), args.ticks, args.history, args.labels, stage
        )
        stage.rename(args.out)


if __name__ == "__main__":
    main()
