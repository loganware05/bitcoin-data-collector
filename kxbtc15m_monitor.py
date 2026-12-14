"""High-frequency KXBTC15M monitor loop (paper decisions only).

Default poll interval: 10 seconds. Does not touch paper_buy_no_v1 day clock.
Never places Kalshi orders.
"""

from __future__ import annotations

import argparse
import logging
import os
import time
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from kalshi_client import KalshiClient, NormalizedMarket
from kxbtc15m_decision_engine import Kxbtc15mDecisionConfig, build_decision_report
from kxbtc15m_depth import atomic_json, capture
from kxbtc15m_event_parser import is_kxbtc15m_market
from kxbtc15m_evidence import VERSION, unique_verified
from kxbtc15m_index_provider import resolve_index_cascade

logger = logging.getLogger(__name__)

DEFAULT_POLL_SECONDS = 10.0
MIN_POLL_SECONDS = 5.0
MAX_POLL_SECONDS = 15.0


def _now_iso() -> str:
    return datetime.now(UTC).isoformat()


def _clamp_poll(seconds: float) -> float:
    return max(MIN_POLL_SECONDS, min(MAX_POLL_SECONDS, float(seconds)))


def resolve_settlement_index(
    *,
    explicit: float | None,
    spot_proxy: float | None,
    explicit_source: str | None = None,
    index_file: Path | None = None,
    market_raw: dict[str, Any] | None = None,
    snapshots_dir: Path | None = None,
    cf_brti_value: float | None = None,
    cf_brti_detail: str = "cf_brti",
) -> tuple[float | None, str]:
    """Explicit numbers retain operator provenance regardless of claimed source."""
    quote = resolve_index_cascade(
        operator_value=explicit,
        index_file=index_file,
        cf_brti_value=cf_brti_value,
        cf_brti_detail=cf_brti_detail,
        market_raw=market_raw,
        spot_proxy=spot_proxy,
        snapshots_dir=snapshots_dir,
    )
    return quote.value, quote.source


def monitor_once(
    client: KalshiClient,
    *,
    output_dir: Path,
    settlement_index: float | None = None,
    settlement_index_source: str | None = None,
    spot_proxy: float | None = None,
    index_file: Path | None = None,
    snapshots_dir: Path | None = None,
    annualized_volatility: float | None = None,
    cfg: Kxbtc15mDecisionConfig | None = None,
) -> list[dict[str, Any]]:
    """Fetch KXBTC15M markets once and write decision ticks."""
    cfg = cfg or Kxbtc15mDecisionConfig()
    output_dir.mkdir(parents=True, exist_ok=True)
    result = client.fetch_kxbtc15m_markets()
    market_received = datetime.now(UTC)
    reports: list[dict[str, Any]] = []
    ts = datetime.now(UTC).strftime("%Y%m%dT%H%M%SZ")

    markets: list[NormalizedMarket] = [m for m in result.markets if is_kxbtc15m_market(m)]
    if not markets and result.markets:
        markets = list(result.markets)

    # One CF BRTI fetch per tick (soft-fail when unauthenticated / entitlement missing).
    index_start = time.monotonic()
    cf = client.fetch_cf_brti_observation()
    index_ms = round((time.monotonic() - index_start) * 1000, 2)
    if cf.value is None and cf.detail != "cf_brti_auth_missing":
        result.warnings.append(cf.detail)

    index = resolve_index_cascade(
        operator_value=settlement_index,
        index_file=index_file,
        observation=cf,
        spot_proxy=spot_proxy,
        snapshots_dir=snapshots_dir,
    )
    for market in markets:
        report = build_decision_report(
            market=market,
            settlement_index=index.value,
            settlement_index_source=index.source,
            observation=index,
            market_received=market_received,
            now=datetime.now(UTC),
            annualized_volatility=annualized_volatility,
            cfg=cfg,
        )
        if result.warnings:
            report["api_warnings"] = list(result.warnings)
        reports.append(report)

    # Never resolve competing current contracts by list order.
    if len(reports) > 1:
        for report in reports:
            report["reason_codes"].append("ambiguous_market")
            report.update(
                counts_as_edge_evidence=False,
                recommendation="NO TRADE",
                net_edge=None,
                yes_net_edge=None,
                no_net_edge=None,
                reason="ambiguous_market",
            )

    out = {
        "input_version": VERSION,
        "timestamp": _now_iso(),
        "series": "KXBTC15M",
        "api_available": result.api_available,
        "warnings": result.warnings,
        "count": len(reports),
        "decisions": reports,
        "approved_for_execution": False,
        "settlement_index_source": (
            reports[0]["settlement_index_source"] if len(reports) == 1 else "unavailable"
        ),
        "counts_as_edge_evidence": len(unique_verified(reports)) == 1,
        "note": "Paper monitor tick only; live money denied; does not advance paper_buy_no_v1 clock.",
    }
    path = output_dir / f"kxbtc15m_tick_{ts}.json"
    atomic_json(path, out)
    if os.environ.get("KXBTC15M_CAPTURE_DEPTH") == "1":
        try:
            samples = []
            for report in reports:
                if report["settlement_index_source"] == "cf_benchmarks":
                    receipt, duration = datetime.fromisoformat(cf.received), index_ms
                else:
                    receipt, duration = None, None
                samples.append(capture(client, report, receipt, duration))
            atomic_json(
                output_dir / "depth_v1" / path.name,
                {"version": 1, "decision_file": path.name, "samples": samples},
            )
        except (OSError, ValueError, TypeError, KeyError):
            logger.exception("Companion depth capture failed after decision publication")
    logger.info("Wrote %s (%d decisions)", path, len(reports))
    return reports


def run_loop(
    *,
    output_dir: Path,
    poll_seconds: float = DEFAULT_POLL_SECONDS,
    max_ticks: int | None = None,
    settlement_index: float | None = None,
    settlement_index_source: str | None = None,
    spot_proxy: float | None = None,
    index_file: Path | None = None,
    snapshots_dir: Path | None = None,
    annualized_volatility: float | None = None,
    client: KalshiClient | None = None,
) -> int:
    poll = _clamp_poll(poll_seconds)
    client = client or KalshiClient()
    ticks = 0
    backoff = poll
    while True:
        try:
            monitor_once(
                client,
                output_dir=output_dir,
                settlement_index=settlement_index,
                settlement_index_source=settlement_index_source,
                spot_proxy=spot_proxy,
                index_file=index_file,
                snapshots_dir=snapshots_dir,
                annualized_volatility=annualized_volatility,
            )
            ticks += 1
            backoff = poll
        except Exception as exc:  # noqa: BLE001
            logger.warning("monitor tick failed: %s; backing off", exc)
            backoff = min(backoff * 1.5, 60.0)
        if max_ticks is not None and ticks >= max_ticks:
            return 0
        time.sleep(backoff)


def main(argv: list[str] | None = None) -> int:
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument(
        "--output-dir",
        type=Path,
        default=Path("live_outputs/kxbtc15m"),
        help="Decision tick output directory (separate from hourly_outputs)",
    )
    ap.add_argument("--poll-seconds", type=float, default=DEFAULT_POLL_SECONDS)
    ap.add_argument("--max-ticks", type=int, default=None, help="Stop after N ticks (tests/smoke)")
    ap.add_argument("--once", action="store_true", help="Single tick then exit")
    ap.add_argument("--settlement-index", type=float, default=None)
    ap.add_argument(
        "--settlement-index-source",
        default=None,
        choices=[
            "cf_benchmarks",
            "kalshi_api",
            "exchange_spot_proxy",
            "operator_supplied",
            "file_drop",
            "fixture",
            "unavailable",
        ],
        help="Legacy option. Explicit values are always operator_supplied.",
    )
    ap.add_argument("--index-file", type=Path, default=None, help="JSON file drop for index")
    ap.add_argument("--spot-proxy", type=float, default=None, help="Exchange spot used as index proxy")
    ap.add_argument(
        "--snapshots-dir",
        type=Path,
        default=None,
        help="Optional snapshots dir for spot fallback",
    )
    ap.add_argument("--vol", type=float, default=None)
    args = ap.parse_args(argv)

    explicit_source = args.settlement_index_source
    if args.settlement_index is not None and explicit_source is None:
        explicit_source = "operator_supplied"

    kwargs = dict(
        output_dir=args.output_dir,
        settlement_index=args.settlement_index,
        settlement_index_source=explicit_source,
        spot_proxy=args.spot_proxy,
        index_file=args.index_file,
        snapshots_dir=args.snapshots_dir,
        annualized_volatility=args.vol,
    )

    if args.once or args.max_ticks == 1:
        monitor_once(KalshiClient(), **kwargs)
        return 0
    return run_loop(
        poll_seconds=args.poll_seconds,
        max_ticks=args.max_ticks,
        client=KalshiClient(),
        **kwargs,
    )


if __name__ == "__main__":
    raise SystemExit(main())
