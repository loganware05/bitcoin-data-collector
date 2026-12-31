"""Only independently timestamped signed BRTI observations can verify an index."""

from __future__ import annotations

import json
import math
import os
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path
from typing import Any, Literal

from kxbtc15m_quotes import MAX_AGE, positive, utc

SettlementIndexSource = Literal[
    "cf_benchmarks",
    "kalshi_api",
    "exchange_spot_proxy",
    "operator_supplied",
    "file_drop",
    "fixture",
    "unavailable",
]

# Production / readiness edge evidence (fixtures excluded unless test gate set)
LIVE_EDGE_SOURCES = frozenset({"cf_benchmarks"})


@dataclass(frozen=True)
class SettlementIndexQuote:
    value: float | None
    source: SettlementIndexSource
    detail: str = ""
    instrument: str = ""
    observed: str | None = None
    received: str | None = None


BRTI_DETAIL = "signed:/cfbenchmarks/values:BRTI:value"


def counts_as_edge_evidence(source, *, now=None, allow_fixture=None) -> bool:
    """The legacy fixture switch is only for isolated helper tests, never reports."""
    if isinstance(source, str):
        if allow_fixture is None:
            allow_fixture = os.environ.get("COMPASS_KXBTC15M_ALLOW_FIXTURE_EDGE", "").lower() in {
                "1",
                "true",
                "yes",
            }
        return source == "fixture" and bool(allow_fixture)
    if not isinstance(source, SettlementIndexQuote) or now is None:
        return False
    try:
        observed, received = utc(source.observed), utc(source.received)
        return (
            source.source == "cf_benchmarks"
            and source.instrument == "BRTI"
            and source.detail == BRTI_DETAIL
            and _parse_float(source.value) is not None
            and observed <= received <= utc(now) <= observed + MAX_AGE
        )
    except (ValueError, OverflowError):
        return False


def signed_brti(
    data,
    received: datetime,
    *,
    request_id: str | None = None,
) -> SettlementIndexQuote:
    """Parse the response to the client's signed, current BRTI request only.

    Live Kalshi `GET /trade-api/v2/cfbenchmarks/values?id=BRTI` omits echoed
    `id`/`instrument` inside the JSON body; callers that verified the request
    URL and query parameter may pass `request_id="BRTI"`. Any echoed identifier
    that conflicts with `"BRTI"` is still rejected.
    """
    try:
        received = utc(received)
        body = data["data"]
        rows = body["payload"]
        if body.get("success") is False or data.get("success") is False:
            raise ValueError
        if body.get("success") == 0 or data.get("success") == 0:
            raise ValueError
        if not isinstance(rows, list):
            rows = [rows]
        if not rows:
            raise ValueError
        request_bound = request_id == "BRTI"
        bad_meta = (
            "history",
            "historical",
            "revision",
            "revised",
            "is_revised",
            "amended",
            "settlement_value",
            "expiration_value",
            "avg_60s",
            "average_60s",
            "avg60s",
            "last_60s_windowed_average_15min",
            "error",
            "errors",
        )
        samples = {}
        for row in rows:
            for obj in (data, body, row):
                if not isinstance(obj, dict) or any(
                    obj.get(k, "BRTI") != "BRTI" for k in ("id", "instrument", "index_id", "symbol")
                ):
                    raise ValueError
                if any(k in obj for k in bad_meta):
                    raise ValueError
                if obj.get("success") is False or obj.get("success") == 0:
                    raise ValueError
                if obj.get("status") == "error":
                    raise ValueError
                if obj.get("type", "value") != "value":
                    raise ValueError
            echoed_brti = any(
                obj.get("id") == "BRTI" or obj.get("instrument") == "BRTI"
                for obj in (row, body, data)
            )
            if not echoed_brti and not request_bound:
                raise ValueError
            t = row["time"]
            if type(t) in (int, float):
                t = datetime.fromtimestamp(t / 1000 if t >= 10**11 else t, UTC)
            observed = utc(t)
            price = positive(row["value"])
            if observed > received or samples.setdefault(observed, price) != price:
                raise ValueError
        latest = max(samples)
        q = SettlementIndexQuote(
            float(samples[latest]),
            "cf_benchmarks",
            BRTI_DETAIL,
            "BRTI",
            latest.isoformat(),
            received.isoformat(),
        )
        if counts_as_edge_evidence(q, now=received):
            return q
    except (KeyError, TypeError, ValueError, OverflowError, OSError):
        pass
    return SettlementIndexQuote(None, "unavailable", "invalid_brti_observation")


def _parse_float(value: Any) -> float | None:
    if value is None or isinstance(value, bool):
        return None
    try:
        v = float(value)
    except (TypeError, ValueError, OverflowError):
        return None
    if not math.isfinite(v) or v <= 0:
        return None
    return v


def from_operator_value(value: float | None) -> SettlementIndexQuote:
    if _parse_float(value) is None:
        return SettlementIndexQuote(None, "unavailable", "no operator value")
    return SettlementIndexQuote(float(value), "operator_supplied", "env_or_cli_numeric")


def from_index_file(path: Path | None) -> SettlementIndexQuote:
    if path is None or not path.is_file():
        return SettlementIndexQuote(None, "unavailable", "index_file_missing")
    try:
        raw = json.loads(path.read_text())
    except (OSError, ValueError):
        return SettlementIndexQuote(None, "unavailable", "index_file_error")
    if isinstance(raw, (int, float)):
        v = _parse_float(raw)
        return SettlementIndexQuote(v, "file_drop" if v else "unavailable", "index_file")
    for key in ("settlement_index", "cf_benchmarks_index", "index", "value", "price"):
        v = _parse_float(raw.get(key) if isinstance(raw, dict) else None)
        if v is not None:
            return SettlementIndexQuote(v, "file_drop", "index_file")
    return SettlementIndexQuote(None, "unavailable", "index_file_no_value")


def from_kalshi_market_raw(raw: dict[str, Any] | None) -> SettlementIndexQuote:
    # Targets, payouts and expirations must never be used as observations.
    return SettlementIndexQuote(None, "unavailable", "no_kalshi_index_fields")


def from_spot_proxy(value: float | None, *, detail: str = "spot_proxy") -> SettlementIndexQuote:
    v = _parse_float(value)
    if v is None:
        return SettlementIndexQuote(None, "unavailable", detail)
    return SettlementIndexQuote(v, "exchange_spot_proxy", detail)


def _spot_from_snapshot_raw(raw: Any) -> float | None:
    if not isinstance(raw, dict):
        return None
    price = None
    pd = raw.get("price_data")
    if isinstance(pd, dict):
        price = (
            pd.get("spot_price_usd")
            or pd.get("ohlc_last_close_usd")
            or pd.get("price_usd")
            or pd.get("spot")
        )
    md = raw.get("market_data")
    if price is None and isinstance(md, dict):
        price = md.get("price_usd") or md.get("spot") or md.get("btc_price")
    if price is None:
        price = raw.get("btc_price") or raw.get("price_usd")
    return _parse_float(price)


def from_latest_snapshot(
    snapshots_dir: Path | None,
    *,
    max_lookback: int = 50,
) -> SettlementIndexQuote:
    """Newest snapshot with a usable spot; skip null/incomplete price_data rows."""
    if snapshots_dir is None or not snapshots_dir.is_dir():
        return SettlementIndexQuote(None, "unavailable", "no_snapshots_dir")
    candidates = sorted(snapshots_dir.glob("btc_market_intel_*.json"))
    if not candidates:
        return SettlementIndexQuote(None, "unavailable", "no_snapshots")
    last_error = ""
    for path in reversed(candidates[-max(1, int(max_lookback)) :]):
        try:
            raw = json.loads(path.read_text())
        except (OSError, json.JSONDecodeError) as exc:
            last_error = f"snapshot_error:{exc}"
            continue
        price = _spot_from_snapshot_raw(raw)
        if price is not None:
            return from_spot_proxy(price, detail=f"snapshot:{path.name}")
    if last_error:
        return SettlementIndexQuote(None, "unavailable", last_error)
    return SettlementIndexQuote(
        None,
        "unavailable",
        f"snapshot_no_spot_in_last_{max_lookback}",
    )


def from_cf_brti(
    value: float | None,
    *,
    detail: str = "cf_brti",
) -> SettlementIndexQuote:
    v = _parse_float(value)
    if v is None:
        return SettlementIndexQuote(None, "unavailable", detail)
    return SettlementIndexQuote(v, "cf_benchmarks", detail)


def resolve_index_cascade(
    *,
    operator_value: float | None = None,
    index_file: Path | None = None,
    observation: SettlementIndexQuote | None = None,
    cf_brti_value: float | None = None,
    cf_brti_detail: str = "cf_brti",
    market_raw: dict[str, Any] | None = None,
    spot_proxy: float | None = None,
    snapshots_dir: Path | None = None,
) -> SettlementIndexQuote:
    """Apply approved cascade; first non-unavailable wins."""
    steps = [
        from_operator_value(operator_value) if operator_value is not None else None,
        from_index_file(index_file) if index_file is not None else None,
        observation,
        from_cf_brti(cf_brti_value, detail=cf_brti_detail) if cf_brti_value is not None else None,
        from_kalshi_market_raw(market_raw),
        from_spot_proxy(spot_proxy) if spot_proxy is not None else None,
        from_latest_snapshot(snapshots_dir),
    ]
    for quote in steps:
        if quote is None:
            continue
        if quote.value is not None and quote.source != "unavailable":
            return quote
    return SettlementIndexQuote(None, "unavailable", "cascade_exhausted")


__all__ = [
    "SettlementIndexSource",
    "SettlementIndexQuote",
    "LIVE_EDGE_SOURCES",
    "counts_as_edge_evidence",
    "resolve_index_cascade",
    "from_operator_value",
    "from_index_file",
    "from_cf_brti",
    "from_kalshi_market_raw",
    "from_spot_proxy",
]
