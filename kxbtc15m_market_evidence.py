"""Strict Kalshi market-evidence checks (stdlib-only, read-only, no live orders).

Validation patterns adapted from MIT-licensed `kalshi_toolbox/utils/market_evidence.py`
in `ryanfrigo/kalshi-ai-trading-bot` (ticker/envelope conflict checks, exact
ten-thousandths dollar units, integer-cent vs `*_dollars` consistency, crossed-book
rejection, and finalized-only settlement payouts).
"""

from __future__ import annotations

import math
import re
from typing import Any

MAX_UNITS = 10_000  # 1.0000 dollar in ten-thousandths
_DOLLAR_RE = re.compile(r"(?:0(?:\.[0-9]{1,4})?|1(?:\.0{1,4})?)")

CONFLICT_CHECK_FIELDS = (
    "ticker",
    "series_ticker",
    "event_ticker",
    "status",
    "result",
    "close_time",
    "open_time",
    "quote_time",
    "orderbook_fp",
    "floor_strike",
    "strike_price",
    "yes_strike",
    "cap_strike",
    "expiration_value",
    "finalized_at",
    "settlement_value_dollars",
    "yes_bid",
    "no_bid",
    "yes_ask",
    "no_ask",
    "yes_bid_dollars",
    "no_bid_dollars",
    "yes_ask_dollars",
    "no_ask_dollars",
    "yes_bid_size_fp",
    "no_bid_size_fp",
    "yes_ask_size_fp",
    "no_ask_size_fp",
)


def _is_clean_json(value: Any) -> bool:
    """Reject NaN/Infinity floats recursively without raising."""
    if value is None or isinstance(value, (bool, str, int)):
        return True
    if isinstance(value, float):
        return math.isfinite(value)
    if isinstance(value, list):
        return all(_is_clean_json(v) for v in value)
    if isinstance(value, dict):
        return all(isinstance(k, str) and _is_clean_json(v) for k, v in value.items())
    return False


def dollar_units(value: Any) -> int:
    """Parse a Kalshi probability/dollar amount into exact ten-thousandths (0..10000)."""
    if isinstance(value, bool) or type(value) not in (str, int, float):
        raise ValueError("invalid_dollar_amount")
    if isinstance(value, float) and not math.isfinite(value):
        raise ValueError("invalid_dollar_amount")
    text = str(value).strip()
    if not _DOLLAR_RE.fullmatch(text):
        raise ValueError("invalid_dollar_amount")
    whole, _, fraction = text.partition(".")
    return int(whole) * MAX_UNITS + int(fraction.ljust(4, "0"))


def validate_market_reply(reply: Any, ticker: str) -> dict[str, Any]:
    """Refuse partial, conflicting, or misrouted single-market API replies."""
    if (
        not isinstance(reply, dict)
        or not _is_clean_json(reply)
        or not isinstance(reply.get("market"), dict)
    ):
        raise ValueError("invalid_market_response")
    market = reply["market"]
    if (
        not isinstance(ticker, str)
        or not ticker
        or market.get("ticker") != ticker
        or not isinstance(market.get("status"), str)
        or not market["status"].strip()
    ):
        raise ValueError("unmatched_market")
    for field in CONFLICT_CHECK_FIELDS:
        if field in reply:
            if field not in market:
                raise ValueError(f"conflicting_market_evidence:{field}")
            left, right = reply[field], market[field]
            if type(left) is not type(right) or left != right:
                raise ValueError(f"conflicting_market_evidence:{field}")
    return market


def _issue(code: str, field: str, detail: str) -> dict[str, str]:
    return {"code": code, "field": field, "detail": detail}


def validate_cents_and_dollars(
    raw: dict[str, Any],
    name: str,
) -> tuple[int | None, list[dict[str, str]]]:
    """Validate paired `<name>` (int cents 0..100) and `<name>_dollars` (0..1.0000)."""
    issues: list[dict[str, str]] = []
    cents_val = raw.get(name)
    dollar_key = f"{name}_dollars"
    dollar_val = raw.get(dollar_key)

    cents_units: int | None = None
    if cents_val is not None:
        if type(cents_val) is not int or not 0 <= cents_val <= 100:
            issues.append(
                _issue(
                    "invalid_cents",
                    name,
                    f"expected integer cents 0..100, got {type(cents_val).__name__}",
                )
            )
        else:
            cents_units = cents_val * 100

    parsed_units: int | None = None
    if dollar_val is not None:
        try:
            parsed_units = dollar_units(dollar_val)
        except ValueError:
            sample = repr(dollar_val)
            if len(sample) > 64:
                sample = sample[:61] + "..."
            issues.append(
                _issue(
                    "invalid_dollar_amount",
                    dollar_key,
                    f"expected 0..1 with up to 4 decimals, got {sample}",
                )
            )

    if cents_units is not None and parsed_units is not None and cents_units != parsed_units:
        issues.append(
            _issue(
                "conflicting_units",
                name,
                f"{name}={cents_val} cents conflicts with {dollar_key}={dollar_val!r}",
            )
        )
        return None, issues

    if issues:
        return None, issues

    resolved = parsed_units if parsed_units is not None else cents_units
    return resolved, issues


def inspect_quote_evidence(raw: Any) -> list[dict[str, str]]:
    """Return structured diagnostics for quote completeness and consistency.

    Read-only diagnostic helper: does not mutate `raw` and never invents quotes.
    """
    if not isinstance(raw, dict):
        return [_issue("unavailable_book", "raw", "market raw payload is missing or not a dict")]
    if not _is_clean_json(raw):
        return [_issue("nonfinite_value", "raw", "market raw payload contains non-finite values")]

    issues: list[dict[str, str]] = []
    resolved: dict[str, int | None] = {}
    for name in ("yes_bid", "no_bid", "yes_ask", "no_ask"):
        units, side_issues = validate_cents_and_dollars(raw, name)
        resolved[name] = units
        issues.extend(side_issues)

    yes_bid = resolved["yes_bid"]
    no_bid = resolved["no_bid"]
    yes_ask = resolved["yes_ask"]
    no_ask = resolved["no_ask"]

    if yes_bid is None:
        issues.append(_issue("missing_yes_bid", "yes_bid", "yes bid unavailable"))
    if no_bid is None:
        issues.append(_issue("missing_no_bid", "no_bid", "no bid unavailable"))
    if yes_ask is None:
        issues.append(_issue("missing_yes_ask", "yes_ask", "yes ask unavailable"))
    if no_ask is None:
        issues.append(_issue("missing_no_ask", "no_ask", "no ask unavailable"))

    if yes_bid is not None and no_bid is not None:
        total = yes_bid + no_bid
        if total > MAX_UNITS:
            issues.append(
                _issue(
                    "crossed_bids",
                    "yes_bid,no_bid",
                    f"yes_bid+no_bid={total} exceeds {MAX_UNITS} ten-thousandths",
                )
            )
        elif total == MAX_UNITS:
            issues.append(
                _issue(
                    "locked_or_crossed",
                    "yes_bid,no_bid",
                    f"yes_bid+no_bid={total} leaves zero spread",
                )
            )

    if yes_ask is not None and no_bid is not None and yes_ask != MAX_UNITS - no_bid:
        issues.append(
            _issue(
                "conflicting_ask",
                "yes_ask",
                f"yes_ask={yes_ask} disagrees with 1-no_bid={MAX_UNITS - no_bid}",
            )
        )
    if no_ask is not None and yes_bid is not None and no_ask != MAX_UNITS - yes_bid:
        issues.append(
            _issue(
                "conflicting_ask",
                "no_ask",
                f"no_ask={no_ask} disagrees with 1-yes_bid={MAX_UNITS - yes_bid}",
            )
        )

    return issues


def validate_settlement_payout(
    side: str,
    result: Any,
    value: Any,
    status: Any,
) -> float | None:
    """Return finalized payout in dollars on `side`, or None if unverified/conflicting."""
    if not isinstance(status, str) or status.strip().lower() != "finalized":
        return None
    if not isinstance(result, str) or side not in ("YES", "NO"):
        return None
    normalized_result = result.strip().lower()
    if normalized_result not in ("yes", "no", "scalar"):
        return None
    try:
        amount = None if value is None else dollar_units(value)
    except ValueError:
        return None
    if normalized_result in ("yes", "no"):
        expected = int(normalized_result == "yes")
        if amount is not None and amount != expected * MAX_UNITS:
            return None
        return float(expected if side == "YES" else 1 - expected)
    if amount is None:
        return None
    return (amount if side == "YES" else MAX_UNITS - amount) / MAX_UNITS


__all__ = [
    "MAX_UNITS",
    "CONFLICT_CHECK_FIELDS",
    "dollar_units",
    "validate_market_reply",
    "validate_cents_and_dollars",
    "inspect_quote_evidence",
    "validate_settlement_payout",
]
