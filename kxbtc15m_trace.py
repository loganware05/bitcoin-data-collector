"""Pre-filter decision traceability helpers for KXBTC15M (stdlib-only, paper-only).

Adds compact, structured provenance and rejection reasons without altering
`counts_as_edge_evidence`, `observation_id`, or default observer/gate logic.
"""

from __future__ import annotations

import hashlib
import json
import math
import subprocess
import time
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

TRACE_SCHEMA = "btc15.decision.trace.v1"

REJECTION_FIELD_MAP: dict[str, tuple[str, str]] = {
    "invalid_market": ("ticker", "market ticker, series, or status failed validation"),
    "event_mismatch": ("event_ticker", "event ticker does not match contract ticker"),
    "missing_or_invalid_quote_time": ("quote_time", "quote timestamp missing or invalid"),
    "invalid_quote_window": ("quote_time", "quote timestamp outside active 15m window"),
    "stale_quote": ("quote_time", "quote observation exceeded maximum allowed age"),
    "invalid_book": ("orderbook_fp", "embedded order book is malformed"),
    "book_identity_mismatch": ("orderbook_fp", "order book ticker or timestamp mismatch"),
    "one_sided_book": ("orderbook_fp", "embedded order book missing one side"),
    "invalid_level": ("orderbook_fp", "order book level price or size is invalid"),
    "conflicting_book": ("orderbook_fp", "embedded book conflicts with top-of-book fields"),
    "missing_bid": ("yes_bid,no_bid", "one or both bid quotes missing"),
    "locked_or_crossed": ("yes_bid,no_bid", "book spread is zero or negative"),
    "crossed_bids": ("yes_bid,no_bid", "yes_bid + no_bid exceeds 1.0000"),
    "conflicting_units": ("quote", "integer cents field disagrees with *_dollars field"),
    "conflicting_ask": ("yes_ask,no_ask", "ask disagrees with complement of opposing bid"),
    "price_out_of_range": ("quote", "quote price is outside (0, 1)"),
    "missing_or_conflicting_size": ("size_fp", "top-of-book size missing or inconsistent"),
    "invalid_number": ("quote", "numeric field failed strict decimal validation"),
    "nonpositive_number": ("quote", "numeric field must be strictly positive"),
    "missing_target_or_window": ("target_price,open_time,close_time", "explicit target or 15m window missing"),
    "conflicting_target": ("target_price", "target disagrees across strike fields"),
    "invalid_target": ("target_price", "target strike failed strict validation"),
    "unverified_index": ("settlement_index", "index observation is not verified signed BRTI"),
    "receipt_skew": ("received", "index and quote receipts exceed maximum skew"),
    "synthetic_probability": ("model_probability_up", "override probability used outside fixture mode"),
    "invalid_model_input": ("model_input", "non-finite volatility or directional bias"),
    "missing_or_invalid_model": ("model_probability_up", "model probability unavailable or out of range"),
    "parsed_market_mismatch": ("parsed", "caller-supplied parsed market disagrees with canonical parse"),
    "ambiguous_market": ("markets", "multiple active KXBTC15M contracts returned in one tick"),
    "invalid_evidence": ("observation_id", "post-build evidence verification failed"),
    "api_unavailable": ("api", "Kalshi market API unavailable for tick"),
    "no_open_markets": ("markets", "no open KXBTC15M contracts returned"),
    "filtered_non_series": ("series_ticker", "market excluded because it is not KXBTC15M"),
    "unavailable_book": ("quote", "order book and top-of-book quotes unavailable"),
}

_CACHED_REVISION: str | None = None


def detect_producer_revision(repo_root: Path | None = None) -> str:
    """Resolve current git SHA once, or return 'unknown' without failing."""
    global _CACHED_REVISION
    if repo_root is None and _CACHED_REVISION is not None:
        return _CACHED_REVISION
    root = repo_root or Path(__file__).resolve().parent
    manifest = root / "manifest.json"
    if manifest.is_file():
        try:
            data = json.loads(manifest.read_text())
            if isinstance(data, dict):
                raw_rev = data.get("git_revision")
                rev = raw_rev.strip() if isinstance(raw_rev, str) else ""
                if not rev or rev == "unknown":
                    raw_rel = data.get("release_id")
                    rev = raw_rel.strip() if isinstance(raw_rel, str) else ""
                if rev and rev != "unknown":
                    if repo_root is None:
                        _CACHED_REVISION = rev
                    return rev
        except (OSError, ValueError, TypeError):
            pass
    try:
        out = subprocess.check_output(
            ["git", "-C", str(root), "rev-parse", "HEAD"],
            text=True,
            stderr=subprocess.DEVNULL,
            timeout=2,
        ).strip()
        rev = out or "unknown"
    except (OSError, subprocess.SubprocessError):
        rev = "unknown"
    if repo_root is None and rev != "unknown":
        _CACHED_REVISION = rev
    return rev


def timestamp_precision(value: Any) -> str:
    """Report ISO timestamp fractional precision without truncating the source value."""
    if value is None:
        return "missing"
    if isinstance(value, datetime):
        return "microsecond" if value.microsecond else "second"
    text = str(value).strip()
    if not text:
        return "missing"
    if _parse_utc_iso(text) is None:
        return "invalid"
    if "." not in text:
        return "second"
    frac = text.split(".", 1)[1]
    digits = []
    for ch in frac:
        if ch.isdigit():
            digits.append(ch)
        else:
            break
    n = len(digits)
    if n == 0:
        return "second"
    if n <= 3:
        return "millisecond"
    if n <= 6:
        return "microsecond"
    return "submicrosecond"


def _parse_utc_iso(value: Any) -> datetime | None:
    if value is None:
        return None
    if isinstance(value, datetime):
        return value.astimezone(UTC) if value.tzinfo is not None else None
    text = str(value).strip()
    if not text:
        return None
    if text.endswith("Z"):
        text = text[:-1] + "+00:00"
    try:
        dt = datetime.fromisoformat(text)
    except ValueError:
        return None
    if dt.tzinfo is None:
        return None
    try:
        return dt.astimezone(UTC)
    except OverflowError:
        return None


def sanitize_clock_offset(clock_offset_s: Any) -> float | None:
    """Accept only finite clock offsets strictly under 1 second (matching kxbtc15m_clock)."""
    if (
        clock_offset_s is None
        or isinstance(clock_offset_s, bool)
        or type(clock_offset_s) not in (int, float)
    ):
        return None
    val = float(clock_offset_s)
    if not math.isfinite(val) or abs(val) >= 1.0:
        return None
    return val


def clock_corrected_receipt(receipt_utc: Any, clock_offset_s: float | None) -> str | None:
    """Apply validated clock offset only when available; never fabricate a correction."""
    clean = sanitize_clock_offset(clock_offset_s)
    if clean is None:
        return None
    dt = _parse_utc_iso(receipt_utc)
    if dt is None:
        return None
    try:
        return (dt + timedelta(seconds=clean)).isoformat()
    except (OverflowError, ValueError):
        return None


def structured_rejections(
    codes: list[str] | tuple[str, ...],
    extra: list[dict[str, str]] | None = None,
) -> list[dict[str, str]]:
    """Build deterministic deduplicated structured rejection entries."""
    out: list[dict[str, str]] = []
    seen: set[tuple[str, str]] = set()
    for raw_code in codes:
        code = str(raw_code).strip()
        if not code:
            continue
        field, detail = REJECTION_FIELD_MAP.get(code, ("unknown", code))
        key = (code, field)
        if key in seen:
            continue
        seen.add(key)
        out.append({"code": code, "field": field, "detail": detail})
    for item in extra or []:
        if not isinstance(item, dict):
            continue
        code = str(item.get("code") or "").strip()
        field = str(item.get("field") or "unknown").strip()
        detail = str(item.get("detail") or code).strip()
        if not code:
            continue
        key = (code, field)
        if key in seen:
            continue
        seen.add(key)
        out.append({"code": code, "field": field, "detail": detail})
    return out


def trace_id(
    *,
    producer_revision: str,
    contract_ticker: str | None,
    event_time_utc: str | None = None,
    source_observation_utc: str | None = None,
    index_observation_utc: str | None = None,
    receipt_utc: str | None = None,
    clock_offset_s: float | None = None,
) -> str:
    """Deterministic pre-filter trace hash (distinct from verified edge observation_id)."""
    payload = [
        TRACE_SCHEMA,
        producer_revision,
        contract_ticker or "",
        event_time_utc or "",
        source_observation_utc or "",
        index_observation_utc or "",
        receipt_utc or "",
        sanitize_clock_offset(clock_offset_s),
    ]
    return hashlib.sha256(json.dumps(payload, separators=(",", ":")).encode()).hexdigest()


def build_decision_trace(
    *,
    contract_ticker: str | None,
    event_ticker: str | None,
    strike: float | None,
    event_time_utc: str | None,
    source_observation_utc: str | None,
    index_observation_utc: str | None,
    receipt_utc: str | None,
    clock_offset_s: float | None,
    sequence: int | None,
    monotonic_ns: int | None,
    quote_status: str,
    index_status: str,
    observation_id: str | None,
    book_evidence_issues: list[dict[str, str]],
    rejection_reasons: list[dict[str, str]],
    producer_revision: str | None = None,
    instrument: str = "KXBTC15M",
) -> dict[str, Any]:
    """Build deterministic trace envelope preserved on every decision (accepted or rejected).

    Runtime-local `sequence` and `monotonic_ns` are embedded only when explicitly
    supplied by the caller so content-addressable tick deduplication across roots
    remains deterministic.
    """
    rev = producer_revision or detect_producer_revision()
    clean_offset = sanitize_clock_offset(clock_offset_s)
    trace: dict[str, Any] = {
        "schema": TRACE_SCHEMA,
        "trace_id": trace_id(
            producer_revision=rev,
            contract_ticker=contract_ticker,
            event_time_utc=event_time_utc,
            source_observation_utc=source_observation_utc,
            index_observation_utc=index_observation_utc,
            receipt_utc=receipt_utc,
            clock_offset_s=clean_offset,
        ),
        "producer_revision": rev,
        "instrument": instrument,
        "contract_ticker": contract_ticker,
        "event_ticker": event_ticker,
        "strike": strike,
        "event_time_utc": event_time_utc,
        "source_observation_utc": source_observation_utc,
        "index_observation_utc": index_observation_utc,
        "receipt_utc": receipt_utc,
        "clock_corrected_receipt_utc": clock_corrected_receipt(receipt_utc, clean_offset),
        "clock_offset_s": clean_offset,
        "timestamp_precision": timestamp_precision(source_observation_utc),
        "receipt_precision": timestamp_precision(receipt_utc),
        "quote_status": quote_status,
        "index_status": index_status,
        "pre_filter_captured": True,
        "observation_id": observation_id,
        "book_evidence_issues": book_evidence_issues,
        "rejection_reasons": rejection_reasons,
    }
    if sequence is not None:
        trace["sequence"] = int(sequence)
    if monotonic_ns is not None:
        trace["monotonic_ns"] = int(monotonic_ns)
    return trace


__all__ = [
    "TRACE_SCHEMA",
    "REJECTION_FIELD_MAP",
    "detect_producer_revision",
    "timestamp_precision",
    "sanitize_clock_offset",
    "clock_corrected_receipt",
    "structured_rejections",
    "trace_id",
    "build_decision_trace",
]
