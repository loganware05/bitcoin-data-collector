"""KXBTC15M decision engine — research-stage, paper-only recommendations."""

from __future__ import annotations

import json
import math
from dataclasses import asdict, dataclass
from datetime import UTC, datetime
from decimal import Decimal
from pathlib import Path
from typing import Any, Literal

from kalshi_client import NormalizedMarket, liquidity_score, normalize_market
from kxbtc15m_event_parser import ParsedKxbtc15mMarket, parse_kxbtc15m_market
from kxbtc15m_evidence import VERSION, observation_id, verified
from kxbtc15m_index_provider import SettlementIndexQuote, counts_as_edge_evidence
from kxbtc15m_market_evidence import inspect_quote_evidence
from kxbtc15m_quotes import MAX_SKEW, positive, snapshot, utc
from kxbtc15m_settlement_model import (
    SettlementIndexSource,
    SettlementModelConfig,
    estimate_p_up_settlement,
)
from kxbtc15m_trace import build_decision_trace, structured_rejections

Recommendation = Literal["BUY YES", "BUY NO", "NO TRADE"]


@dataclass(frozen=True)
class Kxbtc15mDecisionConfig:
    min_net_edge: float = 0.10
    min_confidence: float = 0.65
    max_spread: float = 0.08
    min_liquidity_score: float = 0.50
    min_time_remaining_seconds: float = 30.0
    fee_per_contract: float = 0.02
    max_model_p_up_for_buy_yes: float = 0.90
    approved_for_execution: bool = False  # hard lock — live money denied


def _clamp01(x: float) -> float:
    return max(0.0, min(1.0, float(x)))


def build_decision_report(
    *,
    market: NormalizedMarket,
    settlement_index: float | None,
    settlement_index_source: SettlementIndexSource = "unavailable",
    market_received: datetime | None = None,
    observation: SettlementIndexQuote | None = None,
    annualized_volatility: float | None = None,
    directional_bias: float = 0.0,
    parsed: ParsedKxbtc15mMarket | None = None,
    now: datetime | None = None,
    cfg: Kxbtc15mDecisionConfig | None = None,
    model_probability_up_override: float | None = None,
    sequence: int | None = None,
    monotonic_ns: int | None = None,
    clock_offset_s: float | None = None,
    producer_revision: str | None = None,
) -> dict[str, Any]:
    """Produce a KXBTC15M decision report. Missing inputs → NO TRADE."""
    cfg = cfg or Kxbtc15mDecisionConfig()
    if cfg.approved_for_execution is not False:
        raise ValueError("execution_denied")
    now = utc(now or datetime.now(UTC))
    canonical = parse_kxbtc15m_market(market, now=now)
    codes = []
    if parsed is not None and parsed != canonical:
        codes.append("parsed_market_mismatch")
    parsed = canonical
    reasons = list(parsed.parse_warnings)
    quote = None
    try:
        quote = snapshot(market.raw or {}, market.ticker, market_received, now)
    except ValueError as exc:
        codes.append(str(exc))
    if not parsed.explicit_window or parsed.target_price is None:
        codes.append("missing_target_or_window")
    for key in ("floor_strike", "strike_price", "yes_strike"):
        supplied = (market.raw or {}).get(key)
        if supplied is not None:
            try:
                if positive(supplied) != positive(parsed.target_price):
                    codes.append("conflicting_target")
                    break
            except ValueError:
                codes.append("invalid_target")
                break
    if settlement_index is not None and (
        type(settlement_index) not in (int, float) or not 0 < settlement_index < 1e12
    ):
        settlement_index = None
    trusted = (
        isinstance(observation, SettlementIndexQuote)
        and counts_as_edge_evidence(observation, now=now)
        and settlement_index == observation.value
        and settlement_index_source == observation.source
        and parsed.open_time_utc is not None
        and utc(observation.observed) >= parsed.open_time_utc
    )
    fixture = settlement_index_source == "fixture" and observation is None
    if not trusted and not fixture:
        codes.append("unverified_index")
        if settlement_index_source in ("kalshi_api", "cf_benchmarks"):
            settlement_index_source = "unavailable"
            settlement_index = None
    if trusted and quote and abs(utc(observation.received) - utc(quote["received"])) > MAX_SKEW:
        codes.append("receipt_skew")
    if model_probability_up_override is not None and not fixture:
        codes.append("synthetic_probability")
    model_cfg = SettlementModelConfig(fee_per_contract=cfg.fee_per_contract)

    model_p_up: float | None = model_probability_up_override
    drivers: list[str] = []
    if (
        (annualized_volatility is not None and not math.isfinite(annualized_volatility))
        or not math.isfinite(directional_bias)
    ):
        codes.append("invalid_model_input")
        model_p_up = None
    elif model_p_up is None:
        model_p_up, drivers = estimate_p_up_settlement(
            settlement_index=settlement_index,
            target_price=parsed.target_price,
            time_remaining_seconds=parsed.time_remaining_seconds,
            annualized_volatility=annualized_volatility,
            directional_bias=directional_bias,
            cfg=model_cfg,
        )
    else:
        drivers.append("model_probability_up_override")

    if (
        type(model_p_up) not in (int, float)
        or not 0 <= model_p_up <= 1
        or settlement_index is None
        or parsed.target_price is None
    ):
        model_p_up = None
        codes.append("missing_or_invalid_model")
    model_p_down = None if model_p_up is None else _clamp01(1.0 - model_p_up)
    yes_ask = quote["yes_ask"] if quote else market.yes_ask
    no_ask = quote["no_ask"] if quote else market.no_ask
    spread = quote["spread"] if quote else None
    liq = (
        liquidity_score(
            yes_bid=quote["yes_bid"],
            yes_ask=yes_ask,
            volume=market.volume,
            open_interest=market.open_interest,
        )
        if quote
        else None
    )
    yes_edge = no_edge = None
    if not codes:
        probability = Decimal(str(model_p_up))
        fee = Decimal(str(cfg.fee_per_contract))
        yes_edge = float(probability - Decimal(str(yes_ask)) - fee)
        no_edge = float(1 - probability - Decimal(str(no_ask)) - fee)

    quote_factor = 1.0 if (yes_ask is not None and no_ask is not None) else 0.7
    mapping_confidence = _clamp01(0.7 * parsed.mapping_confidence + 0.3 * quote_factor)

    # Forecast confidence ≠ mapping completeness. Conservative until live calibration exists.
    if model_p_up is None:
        forecast_confidence = 0.0
    else:
        base = 0.40
        if trusted:
            base += 0.15
        extremity = abs(float(model_p_up) - 0.5) * 2.0  # 0..1
        # Extreme probs without calibration → lower forecast confidence
        forecast_confidence = _clamp01(base + 0.25 * (1.0 - extremity) + 0.10 * quote_factor)

    # Gate trades on forecast_confidence (not mapping alone).
    confidence = forecast_confidence

    rec: Recommendation = "NO TRADE"
    net_edge: float | None = None

    if model_p_up is None:
        reasons.append("Awaiting live contract data and validated model")
    if settlement_index is None:
        reasons.append("settlement_index missing")
    if parsed.target_price is None:
        reasons.append("target_price missing")
    if parsed.time_remaining_seconds is None:
        reasons.append("time_remaining_seconds missing")
    elif parsed.time_remaining_seconds < cfg.min_time_remaining_seconds:
        reasons.append(
            f"time_remaining_seconds {parsed.time_remaining_seconds:.1f} below min "
            f"{cfg.min_time_remaining_seconds:.1f}"
        )
    if yes_ask is None and no_ask is None:
        reasons.append("missing YES/NO ask quotes")
    if spread is not None and spread > cfg.max_spread:
        reasons.append(f"spread {spread:.4f} exceeds max {cfg.max_spread:.4f}")
    if liq is not None and liq < cfg.min_liquidity_score:
        reasons.append(f"liquidity_score {liq:.4f} below min {cfg.min_liquidity_score:.4f}")
    if confidence < cfg.min_confidence:
        reasons.append(f"forecast_confidence {confidence:.4f} below min {cfg.min_confidence:.4f}")

    hard_block = bool(codes or reasons)
    reasons.extend(codes)

    if not hard_block and model_p_up is not None:
        buy_yes = (
            yes_edge is not None
            and yes_edge >= cfg.min_net_edge
            and model_p_up <= cfg.max_model_p_up_for_buy_yes
            and confidence >= cfg.min_confidence
        )
        buy_no = (
            no_edge is not None and no_edge >= cfg.min_net_edge and confidence >= cfg.min_confidence
        )
        if buy_yes and (no_edge is None or yes_edge >= (no_edge or -1e9)):
            rec = "BUY YES"
            net_edge = yes_edge
        elif buy_no:
            rec = "BUY NO"
            net_edge = no_edge
        else:
            reasons.append("edge below minimum threshold; defaulting to NO TRADE")

    if rec != "NO TRADE":
        reasons.append("Paper recommendation only; approved_for_execution=false; live money denied")

    report = {
        "input_version": VERSION,
        "quote": quote,
        "index_observation": asdict(observation) if trusted else None,
        "reason_codes": codes,
        "series": parsed.series,
        "contract_ticker": parsed.contract_ticker,
        "event_ticker": parsed.event_ticker,
        "title": parsed.title,
        "target_price": parsed.target_price,
        "time_remaining_seconds": parsed.time_remaining_seconds,
        "close_time_utc": parsed.close_time_utc.isoformat() if parsed.close_time_utc else None,
        "open_time_utc": parsed.open_time_utc.isoformat() if parsed.open_time_utc else None,
        "settlement_index": settlement_index,
        "settlement_index_source": settlement_index_source,
        "model_probability_up": None if model_p_up is None else round(_clamp01(model_p_up), 6),
        "model_probability_down": None if model_p_down is None else round(model_p_down, 6),
        "yes_ask": yes_ask,
        "no_ask": no_ask,
        "yes_bid": quote["yes_bid"] if quote else market.yes_bid,
        "no_bid": quote["no_bid"] if quote else market.no_bid,
        "yes_net_edge": None if yes_edge is None else round(yes_edge, 6),
        "no_net_edge": None if no_edge is None else round(no_edge, 6),
        "net_edge": None if net_edge is None else round(net_edge, 6),
        "bid_ask_spread": spread,
        "liquidity_score": liq,
        "confidence": round(confidence, 4),
        "mapping_confidence": round(mapping_confidence, 4),
        "forecast_confidence": round(forecast_confidence, 4),
        "recommendation": rec,
        "reason": "; ".join(dict.fromkeys(reasons)) if reasons else "ok",
        "drivers": drivers,
        "fee_per_contract": cfg.fee_per_contract,
        "approved_for_execution": False,
        "counts_as_edge_evidence": trusted and not codes,
        "timestamp": now.isoformat(),
    }
    book_evidence_issues = inspect_quote_evidence(market.raw)
    if report["counts_as_edge_evidence"]:
        report["observation_id"] = observation_id(report)
        if not verified(report):
            report.pop("observation_id", None)
            report.update(
                counts_as_edge_evidence=False,
                recommendation="NO TRADE",
                net_edge=None,
                yes_net_edge=None,
                no_net_edge=None,
                reason="invalid_evidence",
                reason_codes=["invalid_evidence"],
            )
    final_codes = list(report["reason_codes"])
    rejection_reasons = structured_rejections(
        final_codes,
        extra=[
            item
            for item in book_evidence_issues
            if item["code"] not in ("missing_yes_ask", "missing_no_ask")
        ],
    )
    quote_status = (
        "verified"
        if quote is not None
        else ("unavailable" if not (market.raw or {}) else "rejected")
    )
    index_status = (
        "verified"
        if trusted
        else ("unavailable" if settlement_index is None else "unverified")
    )
    try:
        receipt_iso = utc(market_received).isoformat() if market_received is not None else now.isoformat()
    except (ValueError, TypeError, OverflowError):
        receipt_iso = now.isoformat()
    report["rejection_reasons"] = rejection_reasons
    report["trace"] = build_decision_trace(
        contract_ticker=parsed.contract_ticker,
        event_ticker=parsed.event_ticker,
        strike=parsed.target_price,
        event_time_utc=parsed.close_time_utc.isoformat() if parsed.close_time_utc else None,
        source_observation_utc=quote["observed"] if quote else None,
        index_observation_utc=observation.observed if trusted and observation else None,
        receipt_utc=receipt_iso,
        clock_offset_s=clock_offset_s,
        sequence=sequence,
        monotonic_ns=monotonic_ns,
        quote_status=quote_status,
        index_status=index_status,
        observation_id=report.get("observation_id") if report["counts_as_edge_evidence"] else None,
        book_evidence_issues=book_evidence_issues,
        rejection_reasons=rejection_reasons,
        producer_revision=producer_revision,
        instrument=parsed.series,
    )
    return report


def decide_from_raw_market(
    raw: dict[str, Any],
    *,
    settlement_index: float | None,
    settlement_index_source: SettlementIndexSource = "fixture",
    **kwargs: Any,
) -> dict[str, Any]:
    return build_decision_report(
        market=normalize_market(raw),
        settlement_index=settlement_index,
        settlement_index_source=settlement_index_source,
        **kwargs,
    )


def main(argv: list[str] | None = None) -> int:
    import argparse

    ap = argparse.ArgumentParser(description="KXBTC15M decision report (paper-only)")
    ap.add_argument("--fixture", type=Path, help="Path to fixture market JSON")
    ap.add_argument("--settlement-index", type=float, default=None)
    ap.add_argument(
        "--settlement-index-source",
        default="fixture",
        choices=[
            "cf_benchmarks",
            "kalshi_api",
            "exchange_spot_proxy",
            "operator_supplied",
            "file_drop",
            "fixture",
            "unavailable",
        ],
    )
    ap.add_argument("--vol", type=float, default=None, help="Annualized volatility")
    ap.add_argument("--out", type=Path, default=None)
    args = ap.parse_args(argv)

    if not args.fixture:
        ap.error("--fixture is required (use live client via monitor for API paths)")

    raw = json.loads(args.fixture.read_text())
    if "markets" in raw and isinstance(raw["markets"], list) and raw["markets"]:
        market_raw = raw["markets"][0]
        if args.settlement_index is None:
            args.settlement_index = raw.get("settlement_index")
    else:
        market_raw = raw

    report = decide_from_raw_market(
        market_raw,
        settlement_index=args.settlement_index,
        settlement_index_source=args.settlement_index_source,  # type: ignore[arg-type]
        annualized_volatility=args.vol,
    )
    text = json.dumps(report, indent=2, sort_keys=False)
    if args.out:
        args.out.parent.mkdir(parents=True, exist_ok=True)
        args.out.write_text(text + "\n")
    print(text)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
