"""Versioned BTC15 context feed & purged outcome-join pipeline (Stage 5, stdlib-only).

Preserves the existing 24-hour workflow independently while providing:
- Independently versioned context envelope (`btc15.context.feed.v1`) with collection
  start, per-source availability, completion timestamp, and UTC-aligned schedule slot
- Strict completed-bar & causal availability filtering (`bar_close_utc <= available_at_utc <= decision_utc`)
- Normalized exclusion of future columns, label encodings, settlement fields, and
  post-decision model outputs (resistant to case, separator, and zero-width bypasses)
- Empty/constant features marked unavailable (never silently imputed with 0)
- Separate BTC15 contract outcome join against verified finalized outcomes
- Time-and-contract-grouped splits with overlapping label-horizon purging + embargo
- Train-only standardization/imputation statistics (IEEE-754 constant-column & overflow safe)
- Reduced-feed comparison benchmark before dropping any upstream data request

Never places live orders (`approved_for_execution` is always False).
"""

from __future__ import annotations

import json
import math
import re
from collections import defaultdict
from datetime import UTC, datetime, timedelta
from typing import Any

from kxbtc15m_quotes import utc

CONTEXT_FEED_SCHEMA = "btc15.context.feed.v1"
_TICKER_RE = re.compile(r"KXBTC15M-[A-Z0-9][A-Z0-9.-]{0,47}")
_ZERO_WIDTH_RE = re.compile(r"[\u200b-\u200f\u202a-\u202e\ufeff]")
_SEP_RE = re.compile(r"[\s.\-/]+")
_VERIFIED_PROVENANCE = frozenset({"verified", "stage2_store", "finalized_api"})

# Exact forbidden leakage column names (normalized to lowercase snake_case).
FORBIDDEN_FEATURE_NAMES = frozenset(
    {
        "result",
        "btc_result",
        "kalshi_result",
        "final_result",
        "expiration_value",
        "expiration_value_dollars",
        "expiration_price",
        "settlement",
        "settlement_value",
        "settlement_value_dollars",
        "finalized_at",
        "finalized_at_utc",
        "settled_at",
        "resolved_at",
        "outcome",
        "outcome_up",
        "label",
        "label_24h",
        "target",
        "target_24h",
        "payout",
        "payout_yes",
        "payout_no",
        "recommendation",
        "trade_recommendation",
        "net_edge",
        "yes_edge",
        "no_edge",
        "yes_net_edge",
        "no_net_edge",
        "model_probability_up",
        "model_probability_down",
        "forecast_confidence",
        "realized_pnl",
        "gross_pnl",
        "net_pnl",
        "pnl",
        "win",
        "y_true",
        "forward_return",
        "fwd_ret",
        "next_return",
        "counts_as_edge_evidence",
        "approved_for_execution",
        "approved_for_exec",
    }
)

_FORBIDDEN_PREFIXES = (
    "future_",
    "post_decision_",
    "label_",
    "target_",
    "settlement_",
    "outcome_",
    "realized_pnl",
    "realized_return",
    "realized_outcome",
    "realized_edge",
    "realized_payout",
    "model_prob",
    "pnl_",
    "fwd_",
    "forward_",
    "next_",
)


def _normalize_feature_name(name: str) -> str:
    cleaned = _ZERO_WIDTH_RE.sub("", name).strip().lower()
    cleaned = _SEP_RE.sub("_", cleaned).strip("_")
    return cleaned


def is_forbidden_feature(name: str) -> bool:
    """Return True if `name` is a future, label, settlement, or post-decision output column."""
    if not isinstance(name, str):
        return True
    low = _normalize_feature_name(name)
    if not low:
        return True
    if low in FORBIDDEN_FEATURE_NAMES:
        return True
    return any(low.startswith(prefix) for prefix in _FORBIDDEN_PREFIXES)


def _clean_feature_value(value: Any) -> float | None:
    if value is None or isinstance(value, bool):
        return None
    if isinstance(value, str):
        text = value.strip()
        if not text:
            return None
        try:
            num = float(text)
        except (ValueError, OverflowError):
            return None
        return num if math.isfinite(num) else None
    if type(value) in (int, float):
        try:
            num = float(value)
        except OverflowError:
            return None
        return num if math.isfinite(num) else None
    return None


def align_utc_slot(ts: str | datetime, interval_seconds: int) -> datetime:
    """Floor `ts` to its exact UTC interval boundary."""
    if type(interval_seconds) is not int or interval_seconds <= 0:
        raise ValueError("interval_seconds_must_be_positive_int")
    dt = utc(ts)
    epoch = math.floor(dt.timestamp())
    aligned = (epoch // interval_seconds) * interval_seconds
    return datetime.fromtimestamp(aligned, UTC)


def evaluate_utc_schedule(
    now_utc: str | datetime,
    interval_seconds: int,
    *,
    in_flight_slot: str | datetime | None = None,
    last_completed_slot: str | datetime | None = None,
) -> dict[str, Any]:
    """Decide whether to run a UTC-aligned collection job without stacking delayed runs."""
    now_dt = utc(now_utc)
    slot = align_utc_slot(now_dt, interval_seconds)
    slot_iso = slot.isoformat()
    if in_flight_slot is not None:
        return {
            "run": False,
            "slot_utc": slot_iso,
            "reason": "job_in_flight",
            "in_flight_slot_utc": utc(in_flight_slot).isoformat(),
            "approved_for_execution": False,
        }
    if last_completed_slot is not None:
        last_dt = utc(last_completed_slot)
        if last_dt > now_dt:
            return {
                "run": False,
                "slot_utc": slot_iso,
                "reason": "clock_skew_future_last_completed",
                "last_completed_slot_utc": last_dt.isoformat(),
                "approved_for_execution": False,
            }
        if last_dt >= slot:
            return {
                "run": False,
                "slot_utc": slot_iso,
                "reason": "slot_already_completed",
                "last_completed_slot_utc": last_dt.isoformat(),
                "approved_for_execution": False,
            }
    return {
        "run": True,
        "slot_utc": slot_iso,
        "reason": "due",
        "approved_for_execution": False,
    }


def build_context_snapshot(
    *,
    feed_version: str,
    decision_utc: str | datetime,
    collection_started_utc: str | datetime,
    collection_completed_utc: str | datetime,
    interval_seconds: int,
    raw_fields: dict[str, dict[str, Any]],
    source_meta: dict[str, dict[str, Any]] | None = None,
    contract_ticker: str | None = None,
) -> dict[str, Any]:
    """Build a causal, completed-bar-only BTC15 context snapshot.

    Each entry in `raw_fields` is:
        {feature_name: {"value": ..., "source": "...", "available_at_utc": "...", "bar_close_utc": "..."}}
    """
    if not isinstance(feed_version, str) or not re.fullmatch(r"[A-Za-z0-9._-]{1,64}", feed_version):
        raise ValueError("invalid_feed_version")
    dec_dt = utc(decision_utc)
    start_dt = utc(collection_started_utc)
    end_dt = utc(collection_completed_utc)
    if start_dt > end_dt or end_dt > dec_dt:
        raise ValueError("invalid_collection_window")
    if contract_ticker is not None and (
        not isinstance(contract_ticker, str) or not _TICKER_RE.fullmatch(contract_ticker)
    ):
        raise ValueError("invalid_contract_ticker")

    slot_dt = align_utc_slot(dec_dt, interval_seconds)
    features: dict[str, float | None] = {}
    excluded: dict[str, str] = {}
    unavailable: list[str] = []
    sources: dict[str, dict[str, Any]] = {}

    if source_meta:
        for src_name, meta in sorted(source_meta.items()):
            avail_raw = meta.get("available_at_utc") if isinstance(meta, dict) else None
            avail_ok = False
            avail_iso: str | None = None
            if avail_raw is not None:
                try:
                    avail_dt = utc(avail_raw)
                    avail_iso = avail_dt.isoformat()
                    avail_ok = bool(meta.get("available", True)) and avail_dt <= dec_dt
                except (ValueError, TypeError, OverflowError):
                    avail_ok = False
            sources[src_name] = {
                "available": avail_ok,
                "available_at_utc": avail_iso,
                "reason": None if avail_ok else str((meta or {}).get("reason") or "unavailable_or_late"),
            }

    for name, entry in sorted(raw_fields.items()):
        if is_forbidden_feature(name):
            excluded[name] = "forbidden_leakage_column"
            continue
        if not isinstance(entry, dict):
            features[name] = None
            unavailable.append(name)
            continue

        # Source availability check when `entry["source"]` is declared in `source_meta`.
        src_name = entry.get("source")
        if isinstance(src_name, str) and src_name in sources and not sources[src_name]["available"]:
            excluded[name] = "source_unavailable_or_late"
            continue

        # Causal availability check
        avail_raw = entry.get("available_at_utc")
        if avail_raw is None:
            excluded[name] = "missing_available_at"
            continue
        try:
            avail_dt = utc(avail_raw)
        except (ValueError, TypeError, OverflowError):
            excluded[name] = "invalid_available_at"
            continue
        if avail_dt > dec_dt:
            excluded[name] = "future_available_at"
            continue

        # Completed-bar check (must have closed by decision time AND before/at availability)
        bar_close = entry.get("bar_close_utc")
        if bar_close is not None:
            try:
                bar_close_dt = utc(bar_close)
            except (ValueError, TypeError, OverflowError):
                excluded[name] = "invalid_bar_close"
                continue
            if bar_close_dt > dec_dt:
                excluded[name] = "incomplete_bar"
                continue
            if avail_dt < bar_close_dt:
                excluded[name] = "available_before_bar_close"
                continue

        clean = _clean_feature_value(entry.get("value"))
        features[name] = clean
        if clean is None:
            unavailable.append(name)

    return {
        "schema": CONTEXT_FEED_SCHEMA,
        "feed_version": feed_version,
        "contract_ticker": contract_ticker,
        "utc_slot": slot_dt.isoformat(),
        "decision_utc": dec_dt.isoformat(),
        "collection_started_utc": start_dt.isoformat(),
        "collection_completed_utc": end_dt.isoformat(),
        "source_availability": sources,
        "features": features,
        "unavailable_features": sorted(unavailable),
        "excluded_fields": excluded,
        "horizon_24h_preserved": True,
        "approved_for_execution": False,
    }


def join_btc15_outcomes(
    context_snapshots: list[dict[str, Any]],
    settlement_rows: list[dict[str, Any]],
    *,
    cutoff_utc: str | datetime,
) -> dict[str, Any]:
    """Join causal BTC15 context snapshots against verified finalized outcomes only.

    - Requires verified provenance (allowlist when `provenance` is specified; explicitly
      rejects legacy/unverified/draft/inferred rows).
    - Quarantines any ticker with conflicting `(result, expiration_value, floor_strike, close_time)`
      or non-binary/disputed revisions.
    - Excludes future-received outcomes (`first_received_utc >= cutoff_utc` or
      `finalized_at >= cutoff_utc`), premature receipts (`first_received_utc < close_time`),
      and post-close context snapshots (`decision_utc >= close_time` or `collection_completed_utc >= close_time`).
    """
    cutoff = utc(cutoff_utc)
    facts_by_ticker: dict[str, list[dict[str, Any]]] = defaultdict(list)
    quarantined_tickers: set[str] = set()

    for row in settlement_rows:
        if not isinstance(row, dict):
            continue
        prov = row.get("provenance")
        if prov is not None and str(prov).strip().lower() not in _VERIFIED_PROVENANCE:
            continue
        ticker = row.get("ticker")
        if not isinstance(ticker, str) or not _TICKER_RE.fullmatch(ticker):
            continue
        status = row.get("status")
        if status is not None and str(status).strip().lower() != "finalized":
            continue
        res = row.get("result")
        if res not in ("yes", "no"):
            quarantined_tickers.add(ticker)
            continue
        rec_raw = row.get("first_received_utc")
        close_raw = row.get("close_time")
        strike = row.get("floor_strike")
        exp_val = row.get("expiration_value")
        if not rec_raw or not close_raw or strike in (None, "") or exp_val in (None, ""):
            continue
        try:
            rec_dt = utc(rec_raw)
            close_dt = utc(close_raw)
            fin_raw = row.get("finalized_at")
            if fin_raw is not None and utc(fin_raw) >= cutoff:
                continue
        except (ValueError, TypeError, OverflowError):
            continue
        if rec_dt >= cutoff or close_dt > cutoff or rec_dt < close_dt:
            continue
        facts_by_ticker[ticker].append({**row, "_close_dt": close_dt})

    joined: list[dict[str, Any]] = []
    skipped: dict[str, int] = defaultdict(int)
    for snap in context_snapshots:
        if not isinstance(snap, dict):
            skipped["invalid_snapshot"] += 1
            continue
        ticker = snap.get("contract_ticker")
        if not isinstance(ticker, str) or not _TICKER_RE.fullmatch(ticker):
            skipped["missing_contract_ticker"] += 1
            continue
        if ticker in quarantined_tickers:
            skipped["conflicting_outcome"] += 1
            continue
        revisions = facts_by_ticker.get(ticker, [])
        if not revisions:
            skipped["no_finalized_outcome"] += 1
            continue
        distinct_results = {
            (r["result"], str(r["expiration_value"]), str(r["floor_strike"]), r["_close_dt"].isoformat())
            for r in revisions
        }
        if len(distinct_results) > 1:
            skipped["conflicting_outcome"] += 1
            continue
        fact = revisions[0]
        try:
            dec_dt = utc(snap["decision_utc"])
            comp_raw = snap.get("collection_completed_utc")
            comp_dt = utc(comp_raw) if comp_raw is not None else dec_dt
        except (KeyError, ValueError, TypeError, OverflowError):
            skipped["invalid_decision_utc"] += 1
            continue
        if dec_dt >= fact["_close_dt"] or comp_dt >= fact["_close_dt"]:
            skipped["post_close_context"] += 1
            continue
        feats = snap.get("features")
        if not isinstance(feats, dict):
            skipped["invalid_features"] += 1
            continue
        if any(is_forbidden_feature(k) for k in feats):
            skipped["leakage_column_detected"] += 1
            continue
        joined.append(
            {
                "contract_ticker": ticker,
                "feed_version": snap.get("feed_version"),
                "decision_utc": dec_dt.isoformat(),
                "label_end_utc": fact["_close_dt"].isoformat(),
                "features": dict(feats),
                "outcome_up": 1 if fact["result"] == "yes" else 0,
                "approved_for_execution": False,
            }
        )

    return {
        "joined": joined,
        "joined_count": len(joined),
        "skipped": dict(skipped),
        "horizon_24h_preserved": True,
        "approved_for_execution": False,
    }


def purged_time_contract_split(
    rows: list[dict[str, Any]],
    *,
    train_end_utc: str | datetime,
    embargo_seconds: int = 900,
) -> dict[str, Any]:
    """Split rows by time and contract, purging overlapping label horizons from train."""
    if type(embargo_seconds) is not int or embargo_seconds < 0:
        raise ValueError("embargo_seconds_must_be_nonnegative_int")
    boundary = utc(train_end_utc)
    embargo = timedelta(seconds=embargo_seconds)

    validated: list[tuple[dict[str, Any], str, datetime, datetime]] = []
    for row in rows:
        ticker = row.get("contract_ticker")
        if not isinstance(ticker, str) or not _TICKER_RE.fullmatch(ticker):
            raise ValueError(f"invalid_contract_ticker:{ticker!r}")
        dec_dt = utc(row["decision_utc"])
        label_end_dt = utc(row["label_end_utc"])
        if label_end_dt < dec_dt:
            raise ValueError(f"invalid_label_horizon:{ticker}")
        validated.append((row, ticker, dec_dt, label_end_dt))

    eval_contracts: set[str] = {
        ticker for _, ticker, dec_dt, _ in validated if dec_dt >= boundary
    }

    raw_train: list[tuple[dict[str, Any], str, datetime, datetime]] = []
    eval_items: list[tuple[dict[str, Any], str, datetime, datetime]] = []
    for item in validated:
        if item[1] in eval_contracts or item[2] >= boundary:
            eval_items.append(item)
        else:
            raw_train.append(item)

    purge_cutoff = boundary - embargo
    if eval_items:
        min_eval_dec = min(item[2] for item in eval_items)
        purge_cutoff = min(purge_cutoff, min_eval_dec - embargo)

    train_rows: list[dict[str, Any]] = []
    purged_rows: list[dict[str, Any]] = []
    train_contracts: set[str] = set()
    for row, ticker, _, label_end_dt in raw_train:
        if label_end_dt >= purge_cutoff:
            purged_rows.append(row)
        else:
            train_rows.append(row)
            train_contracts.add(ticker)

    if not train_contracts.isdisjoint(eval_contracts):
        raise ValueError("contract_split_leakage")

    return {
        "train": train_rows,
        "eval": [item[0] for item in eval_items],
        "purged_count": len(purged_rows),
        "train_contracts": len(train_contracts),
        "eval_contracts": len(eval_contracts),
        "purge_cutoff_utc": purge_cutoff.isoformat(),
        "approved_for_execution": False,
    }


def fit_transform_train_only(
    train_rows: list[dict[str, Any]],
    eval_rows: list[dict[str, Any]],
    feature_names: list[str],
) -> dict[str, Any]:
    """Fit mean/std/median imputers & z-score scalers STRICTLY on `train_rows`."""
    for name in feature_names:
        if is_forbidden_feature(name):
            raise ValueError(f"forbidden_feature:{name}")
    if not train_rows:
        raise ValueError("empty_train_rows")

    stats: dict[str, dict[str, float]] = {}
    unavailable_columns: list[str] = []
    active_features: list[str] = []

    for name in sorted(set(feature_names)):
        vals = []
        for row in train_rows:
            v = _clean_feature_value((row.get("features") or {}).get(name))
            if v is not None:
                vals.append(v)
        # Drop empty OR constant columns BEFORE variance (avoids IEEE-754 float noise on [0.1, 0.1, 0.1]).
        if not vals or min(vals) == max(vals):
            unavailable_columns.append(name)
            continue
        mean = sum(vals) / len(vals)
        if not math.isfinite(mean):
            unavailable_columns.append(name)
            continue
        try:
            var = sum((v - mean) ** 2 for v in vals) / len(vals)
            std = math.sqrt(var)
        except OverflowError:
            unavailable_columns.append(name)
            continue
        if not math.isfinite(std) or std <= 0.0:
            unavailable_columns.append(name)
            continue
        sorted_vals = sorted(vals)
        mid = len(sorted_vals) // 2
        median = (
            sorted_vals[mid]
            if len(sorted_vals) % 2 == 1
            else (sorted_vals[mid - 1] + sorted_vals[mid]) / 2.0
        )
        if not math.isfinite(median):
            unavailable_columns.append(name)
            continue
        stats[name] = {"mean": mean, "std": std, "median": median, "n_train_non_null": float(len(vals))}
        active_features.append(name)

    def _transform(rows: list[dict[str, Any]]) -> list[dict[str, Any]]:
        out: list[dict[str, Any]] = []
        for row in rows:
            feats = row.get("features") or {}
            transformed: dict[str, float] = {}
            missing_flags: dict[str, int] = {}
            for name in active_features:
                st = stats[name]
                raw_v = _clean_feature_value(feats.get(name))
                if raw_v is None:
                    missing_flags[name] = 1
                    scaled = (st["median"] - st["mean"]) / st["std"]
                else:
                    missing_flags[name] = 0
                    scaled = (raw_v - st["mean"]) / st["std"]
                if not math.isfinite(scaled):
                    missing_flags[name] = 1
                    scaled = 0.0
                transformed[name] = scaled
            out.append(
                {
                    "contract_ticker": row["contract_ticker"],
                    "decision_utc": row["decision_utc"],
                    "outcome_up": row.get("outcome_up"),
                    "features_scaled": transformed,
                    "missing_flags": missing_flags,
                }
            )
        return out

    return {
        "active_features": active_features,
        "unavailable_columns": unavailable_columns,
        "train_stats": stats,
        "train_transformed": _transform(train_rows),
        "eval_transformed": _transform(eval_rows),
        "approved_for_execution": False,
    }


def benchmark_reduced_feeds(
    snapshots: list[dict[str, Any]],
    *,
    full_features: list[str],
    reduced_features: list[str],
) -> dict[str, Any]:
    """Compare coverage & payload footprint of full vs reduced feature sets before dropping feeds."""
    full_cols = sorted(set(full_features))
    red_cols = sorted(set(reduced_features))

    def _measure(cols: list[str]) -> dict[str, Any]:
        total_cells = len(snapshots) * len(cols)
        non_null = 0
        payload_bytes = 0
        for snap in snapshots:
            feats = snap.get("features") or {}
            subset = {c: _clean_feature_value(feats.get(c)) for c in cols}
            non_null += sum(1 for v in subset.values() if v is not None)
            payload_bytes += len(json.dumps(subset, allow_nan=False).encode("utf-8"))
        return {
            "feature_count": len(cols),
            "non_null_rate": round(non_null / total_cells, 4) if total_cells else 0.0,
            "total_bytes": payload_bytes,
            "avg_bytes_per_snapshot": round(payload_bytes / len(snapshots), 1) if snapshots else 0.0,
        }

    full_m = _measure(full_cols)
    red_m = _measure(red_cols)
    savings_pct = (
        round((1.0 - red_m["total_bytes"] / full_m["total_bytes"]) * 100.0, 2)
        if full_m["total_bytes"] > 0
        else 0.0
    )
    return {
        "full": full_m,
        "reduced": red_m,
        "byte_savings_pct": savings_pct,
        "dropped_features": sorted(set(full_cols) - set(red_cols)),
        "approved_for_execution": False,
    }


__all__ = [
    "CONTEXT_FEED_SCHEMA",
    "FORBIDDEN_FEATURE_NAMES",
    "is_forbidden_feature",
    "align_utc_slot",
    "evaluate_utc_schedule",
    "build_context_snapshot",
    "join_btc15_outcomes",
    "purged_time_contract_split",
    "fit_transform_train_only",
    "benchmark_reduced_feeds",
]
