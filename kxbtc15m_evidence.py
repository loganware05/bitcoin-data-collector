"""Validate persisted paper observations using the original decision cutoff."""

import hashlib
import json

from kxbtc15m_index_provider import SettlementIndexQuote, counts_as_edge_evidence
from kxbtc15m_quotes import MAX_SKEW, positive, snapshot, utc

VERSION = 1


def observation_id(row):
    # Retries with a different local receipt are still the same source observation.
    key = [row["contract_ticker"], row["quote"]["observed"], row["index_observation"]["observed"]]
    return hashlib.sha256(json.dumps(key).encode()).hexdigest()


def verified(row):
    """Recheck data rather than trusting the envelope, source label or flag alone."""
    try:
        if (
            row.get("counts_as_edge_evidence") is not True
            or row.get("approved_for_execution") is not False
            or type(row.get("input_version")) is not int
            or row["input_version"] != VERSION
            or row["series"] != "KXBTC15M"
            or row.get("reason_codes") != []
            or row["observation_id"] != observation_id(row)
        ):
            return False
        now = utc(row["timestamp"])
        index = SettlementIndexQuote(**row["index_observation"])
        quote = row["quote"]
        positive(row["target_price"])
        if (
            type(row["settlement_index"]) not in (float, int)
            or type(row["model_probability_up"]) not in (float, int)
            or not 0 <= row["model_probability_up"] <= 1
            or row["time_remaining_seconds"] != (utc(row["close_time_utc"]) - now).total_seconds()
        ):
            return False
        if (
            not counts_as_edge_evidence(index, now=now)
            or row["settlement_index_source"] != index.source
            or row["settlement_index"] != index.value
            or utc(index.observed) < utc(row["open_time_utc"])
            or abs(utc(index.received) - utc(quote["received"])) > MAX_SKEW
        ):
            return False
        raw = dict(
            ticker=row["contract_ticker"],
            event_ticker=row["event_ticker"],
            open_time=row["open_time_utc"],
            close_time=row["close_time_utc"],
            quote_time=quote["observed"],
        )
        for side in ("yes", "no"):
            raw[side + "_bid_dollars"] = row[side + "_bid"]
            raw[side + "_bid_size_fp"] = quote[side + "_bid_size"]
            if quote[side + "_origin"] == "observed":
                raw[side + "_ask_dollars"] = row[side + "_ask"]
            if row[side + "_ask"] != quote[side + "_ask"]:
                return False
        return (
            row["bid_ask_spread"] == quote["spread"]
            and snapshot(raw, row["contract_ticker"], quote["received"], now) == quote
        )
    except (ValueError, TypeError, KeyError, OverflowError, AttributeError):
        return False


def unique_verified(rows):
    """Collapse re-receipts. Conflicting source values quarantine the identity."""
    accepted, facts, conflicts = {}, {}, set()
    for row in rows:
        if not verified(row):
            continue
        key = row["observation_id"]
        fact = (
            row["target_price"],
            row["settlement_index"],
            {k: v for k, v in row["quote"].items() if k != "received"},
        )
        if facts.setdefault(key, fact) != fact:
            conflicts.add(key)
        accepted.setdefault(key, row)
    return [row for key, row in accepted.items() if key not in conflicts]


def envelope_valid(payload):
    rows = payload.get("decisions")
    try:
        if utc(payload["timestamp"]) < utc(rows[0]["timestamp"]):
            return False
    except (ValueError, TypeError, OverflowError, KeyError, IndexError):
        return False
    return (
        payload.get("approved_for_execution") is False
        and payload.get("counts_as_edge_evidence") is True
        and payload.get("series") == "KXBTC15M"
        and type(payload.get("input_version")) is int
        and payload.get("input_version") == VERSION
        and payload.get("settlement_index_source") == "cf_benchmarks"
        and isinstance(rows, list)
        and len(rows) == 1
        and payload.get("count") == 1
    )
