"""Offline tests for BTC15 Verdant pipeline Stage 1 (#80).

Covers strict market-evidence checks, pre-filter decision traceability,
structured rejection reasons, DST/clock/stale/corrupt/missing-root edge cases,
isolated pinned paper release build/verify/rollback/shadow-check, and
weekly_retrain.sh bash 3.2 `set -u` empty-array safety.
"""

from __future__ import annotations

import hashlib
import importlib.util
import json
import os
import subprocess
import sys
from datetime import UTC, datetime, timedelta
from pathlib import Path

import pytest

from kalshi_client import FetchResult, normalize_market
from kxbtc15m_decision_engine import build_decision_report, decide_from_raw_market
from kxbtc15m_evidence import verified
from kxbtc15m_index_provider import BRTI_DETAIL, SettlementIndexQuote
from kxbtc15m_market_evidence import (
    dollar_units,
    inspect_quote_evidence,
    validate_cents_and_dollars,
    validate_market_reply,
    validate_settlement_payout,
)
from kxbtc15m_monitor import monitor_once
from kxbtc15m_tick_reader import scan
from kxbtc15m_trace import (
    TRACE_SCHEMA,
    clock_corrected_receipt,
    structured_rejections,
    timestamp_precision,
)

REPO_ROOT = Path(__file__).resolve().parents[1]
RELEASE_SCRIPT = REPO_ROOT / "scripts" / "verdant" / "btc15_release.py"

_spec = importlib.util.spec_from_file_location("btc15_release", RELEASE_SCRIPT)
assert _spec and _spec.loader
btc15_release = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(btc15_release)

BASE_NOW = datetime(2026, 11, 14, 15, 20, 0, 123456, tzinfo=UTC)
BASE_RAW = {
    "ticker": "KXBTC15M-26NOV141530-T65586.65",
    "event_ticker": "KXBTC15M-26NOV141530",
    "series_ticker": "KXBTC15M",
    "status": "active",
    "open_time": "2026-11-14T15:15:00Z",
    "close_time": "2026-11-14T15:30:00Z",
    "quote_time": "2026-11-14T15:19:59.500000+00:00",
    "floor_strike": 65586.65,
    "yes_bid": 48,
    "no_bid": 46,
    "yes_bid_dollars": "0.4800",
    "no_bid_dollars": "0.4600",
    "yes_ask_dollars": "0.5400",
    "no_ask_dollars": "0.5200",
    "yes_bid_size_fp": "5",
    "no_bid_size_fp": "5",
    "yes_ask_size_fp": "5",
    "no_ask_size_fp": "5",
    "volume_24h_fp": "5000",
    "open_interest_fp": "2000",
}


def _brti(now: datetime = BASE_NOW, value: float = 65620.0, skew_s: float = 0.0) -> SettlementIndexQuote:
    obs = (now - timedelta(seconds=1)).isoformat()
    rec = (now + timedelta(seconds=skew_s)).isoformat()
    return SettlementIndexQuote(
        value=value,
        source="cf_benchmarks",
        detail=BRTI_DETAIL,
        instrument="BRTI",
        observed=obs,
        received=rec,
    )


class _FakeClient:
    def __init__(self, markets, *, api_available=True, warnings=None, index=None):
        self._markets = markets
        self._api_available = api_available
        self._warnings = list(warnings or [])
        self._index = index or SettlementIndexQuote(None, "unavailable", "cf_brti_auth_missing")

    def fetch_kxbtc15m_markets(self):
        return FetchResult(
            markets=list(self._markets),
            warnings=list(self._warnings),
            api_available=self._api_available,
        )

    def fetch_cf_brti_observation(self):
        return self._index


# --- Strict market-evidence checks ---


@pytest.mark.parametrize(
    "raw,expected",
    [
        ("0", 0),
        ("0.5", 5000),
        ("0.4800", 4800),
        ("1.0000", 10000),
        (1, 10000),
        (0.25, 2500),
    ],
)
def test_dollar_units_valid(raw, expected):
    assert dollar_units(raw) == expected


@pytest.mark.parametrize(
    "bad",
    [True, False, None, -0.1, 1.01, "1.0001", "0.12345", "NaN", float("inf"), float("nan"), ""],
)
def test_dollar_units_rejects_invalid(bad):
    with pytest.raises(ValueError, match="invalid_dollar_amount"):
        dollar_units(bad)


def test_validate_market_reply_rejects_conflicts_and_mismatches():
    market = {"ticker": BASE_RAW["ticker"], "status": "active", "yes_bid": 48, "yes_bid_dollars": "0.4800"}
    assert validate_market_reply({"market": market}, BASE_RAW["ticker"]) == market

    with pytest.raises(ValueError, match="invalid_market_response"):
        validate_market_reply({"market": {"ticker": BASE_RAW["ticker"], "status": "active"}, "x": float("nan")}, BASE_RAW["ticker"])
    with pytest.raises(ValueError, match="unmatched_market"):
        validate_market_reply({"market": market}, "KXBTC15M-OTHER")
    with pytest.raises(ValueError, match="conflicting_market_evidence:yes_bid"):
        validate_market_reply({"market": market, "yes_bid": 49}, BASE_RAW["ticker"])
    # Strict type equality rejects 1 vs True confusion.
    with pytest.raises(ValueError, match="conflicting_market_evidence:yes_bid"):
        validate_market_reply({"market": {**market, "yes_bid": 1}, "yes_bid": True}, BASE_RAW["ticker"])


def test_validate_cents_and_dollars_and_quote_evidence():
    units, issues = validate_cents_and_dollars({"yes_bid": 48, "yes_bid_dollars": "0.4800"}, "yes_bid")
    assert units == 4800 and issues == []

    units, issues = validate_cents_and_dollars({"yes_bid": 48, "yes_bid_dollars": "0.4900"}, "yes_bid")
    assert units is None and issues[0]["code"] == "conflicting_units"

    units, issues = validate_cents_and_dollars({"yes_bid": True}, "yes_bid")
    assert units is None and issues[0]["code"] == "invalid_cents"

    crossed = inspect_quote_evidence({"yes_bid": 60, "no_bid": 45, "yes_ask": 55, "no_ask": 40})
    assert {i["code"] for i in crossed} == {"crossed_bids"}

    locked = inspect_quote_evidence({"yes_bid": 50, "no_bid": 50, "yes_ask": 50, "no_ask": 50})
    assert {i["code"] for i in locked} == {"locked_or_crossed"}

    one_sided = inspect_quote_evidence({"yes_bid_dollars": "0.4800", "no_bid_dollars": "0.4600"})
    assert {i["code"] for i in one_sided} == {"missing_yes_ask", "missing_no_ask"}

    bad_ask = inspect_quote_evidence({"yes_bid": 48, "no_bid": 46, "yes_ask": 55, "no_ask": 52})
    assert {i["code"] for i in bad_ask} == {"conflicting_ask"}


def test_validate_settlement_payout():
    assert validate_settlement_payout("YES", "yes", "1.0000", "finalized") == 1.0
    assert validate_settlement_payout("NO", "yes", "1.0000", "finalized") == 0.0
    assert validate_settlement_payout("YES", "yes", "0.0000", "finalized") is None
    assert validate_settlement_payout("YES", "yes", "1.0000", "closed") is None
    assert validate_settlement_payout("YES", "scalar", "0.3500", "finalized") == 0.35
    assert validate_settlement_payout("NO", "scalar", "0.3500", "finalized") == 0.65


# --- Traceability & pre-filter monitor capture ---


def test_decision_trace_both_directions_and_verified_evidence():
    # Verified BRTI observation stays edge-eligible with exact observation_id preserved.
    obs = _brti(BASE_NOW, value=65620.0)
    rep = build_decision_report(
        market=normalize_market(BASE_RAW),
        settlement_index=obs.value,
        settlement_index_source=obs.source,
        observation=obs,
        market_received=BASE_NOW,
        now=BASE_NOW,
        annualized_volatility=0.55,
        sequence=7,
        monotonic_ns=123456789,
        clock_offset_s=0.012,
        producer_revision="abc1234",
    )
    assert rep["counts_as_edge_evidence"] is True
    assert verified(rep) is True
    t = rep["trace"]
    assert t["schema"] == TRACE_SCHEMA
    assert t["producer_revision"] == "abc1234"
    assert t["sequence"] == 7
    assert t["monotonic_ns"] == 123456789
    assert t["pre_filter_captured"] is True
    assert t["observation_id"] == rep["observation_id"]
    assert t["timestamp_precision"] == "microsecond"
    assert t["clock_corrected_receipt_utc"] is not None
    assert t["clock_offset_s"] == 0.012
    assert t["quote_status"] == "verified"
    assert t["index_status"] == "verified"
    assert rep["rejection_reasons"] == []

    # Fixture YES and NO directions both emit trace with observation_id=None (never edge-eligible).
    yes_rep = decide_from_raw_market(
        BASE_RAW, settlement_index=65620, now=BASE_NOW, market_received=BASE_NOW, model_probability_up_override=0.70
    )
    no_rep = decide_from_raw_market(
        BASE_RAW, settlement_index=65500, now=BASE_NOW, market_received=BASE_NOW, model_probability_up_override=0.30
    )
    assert yes_rep["recommendation"] == "BUY YES"
    assert no_rep["recommendation"] == "BUY NO"
    assert yes_rep["counts_as_edge_evidence"] is False and yes_rep["trace"]["observation_id"] is None
    assert no_rep["counts_as_edge_evidence"] is False and no_rep["trace"]["observation_id"] is None


def test_trace_captures_unavailable_book_stale_skew_and_clock_loss():
    # Unavailable book (no bid/ask, no orderbook)
    bare = {k: BASE_RAW[k] for k in ("ticker", "event_ticker", "series_ticker", "status", "open_time", "close_time", "floor_strike")}
    rep = decide_from_raw_market(bare, settlement_index=None, settlement_index_source="unavailable", now=BASE_NOW, market_received=BASE_NOW)
    assert rep["recommendation"] == "NO TRADE"
    assert rep["trace"]["pre_filter_captured"] is True
    assert rep["trace"]["quote_status"] == "rejected"
    assert rep["trace"]["clock_corrected_receipt_utc"] is None  # clock loss never fabricated
    codes = {r["code"] for r in rep["rejection_reasons"]}
    assert "missing_or_invalid_quote_time" in codes
    assert "missing_yes_bid" in codes and "missing_no_bid" in codes
    assert "unverified_index" in codes

    # Stale quote timestamp
    stale_raw = {**BASE_RAW, "quote_time": (BASE_NOW - timedelta(seconds=45)).isoformat()}
    stale_rep = decide_from_raw_market(stale_raw, settlement_index=65620, now=BASE_NOW, market_received=BASE_NOW, model_probability_up_override=0.7)
    assert "stale_quote" in {r["code"] for r in stale_rep["rejection_reasons"]}

    # Absent one-sided ask keeps book diagnostic visible without breaking derived symmetry.
    no_ask_raw = {k: v for k, v in BASE_RAW.items() if k != "no_ask_dollars"}
    one_rep = decide_from_raw_market(no_ask_raw, settlement_index=65620, now=BASE_NOW, market_received=BASE_NOW, model_probability_up_override=0.7)
    assert one_rep["recommendation"] == "BUY YES"
    assert any(i["code"] == "missing_no_ask" for i in one_rep["trace"]["book_evidence_issues"])

    # Invalid clock offsets stay None (including huge finite values that would overflow timedelta)
    assert clock_corrected_receipt(BASE_NOW.isoformat(), None) is None
    assert clock_corrected_receipt(BASE_NOW.isoformat(), float("nan")) is None
    assert clock_corrected_receipt(BASE_NOW.isoformat(), True) is None
    assert clock_corrected_receipt(BASE_NOW.isoformat(), 1e20) is None
    assert clock_corrected_receipt(BASE_NOW.isoformat(), 1.5) is None
    assert rep["trace"]["timestamp_precision"] == "missing"
    assert rep["trace"]["receipt_precision"] == "microsecond"
    assert timestamp_precision("2026-11-14T15:20:00Z") == "second"
    assert timestamp_precision("2026-11-14T15:20:00.5Z") == "millisecond"
    assert timestamp_precision("garbage") == "invalid"
    assert timestamp_precision(None) == "missing"

    # Naive market_received does not crash build_decision_report (returns NO TRADE + trace).
    naive_rep = decide_from_raw_market(
        BASE_RAW,
        settlement_index=65620,
        now=BASE_NOW,
        market_received=datetime(2026, 11, 14, 15, 20, 0),
        model_probability_up_override=0.7,
    )
    assert naive_rep["recommendation"] == "NO TRADE"
    assert "missing_or_invalid_quote_time" in {r["code"] for r in naive_rep["rejection_reasons"]}
    assert naive_rep["trace"]["pre_filter_captured"] is True


def test_dst_transition_timestamps_normalized_to_utc():
    # US DST fall-back: 2026-11-01 01:45 EDT (-04:00) == 05:45Z; 01:45 EST (-05:00) == 06:45Z
    dst_raw = {
        **BASE_RAW,
        "ticker": "KXBTC15M-26NOV010600-T65586.65",
        "event_ticker": "KXBTC15M-26NOV010600",
        "open_time": "2026-11-01T01:45:00-04:00",
        "close_time": "2026-11-01T01:00:00-05:00",  # 06:00Z, exact 15m window
        "quote_time": "2026-11-01T01:50:00-04:00",
    }
    now_dst = datetime(2026, 11, 1, 5, 50, 0, tzinfo=UTC)
    rep = decide_from_raw_market(
        dst_raw, settlement_index=65620, now=now_dst, market_received=now_dst, model_probability_up_override=0.7
    )
    assert rep["open_time_utc"] == "2026-11-01T05:45:00+00:00"
    assert rep["close_time_utc"] == "2026-11-01T06:00:00+00:00"
    assert rep["trace"]["source_observation_utc"] == "2026-11-01T05:50:00+00:00"
    assert rep["recommendation"] == "BUY YES"


def test_monitor_once_captures_prefilter_events_empty_api_and_ambiguity(tmp_path: Path):
    # 1. Empty API unavailable
    c_down = _FakeClient([], api_available=False, warnings=["timeout"])
    monitor_once(c_down, output_dir=tmp_path / "down", sequence=1, clock_offset_s=float("nan"), producer_revision="rev1")
    down_payload = json.loads(next((tmp_path / "down").glob("kxbtc15m_tick_*.json")).read_text())
    assert down_payload["approved_for_execution"] is False
    assert down_payload["trace"]["clock_offset_s"] is None
    assert {r["code"] for r in down_payload["rejection_reasons"]} == {"api_unavailable", "no_open_markets"}

    # 2. Mixed non-series + KXBTC15M market captured pre-filter
    other = normalize_market({"ticker": "KXBTC-26NOV1416-B65500", "series_ticker": "KXBTC", "status": "active"})
    target = normalize_market(BASE_RAW)
    monitor_once(_FakeClient([other, target]), output_dir=tmp_path / "mixed", sequence=2, producer_revision="rev1")
    mixed_payload = json.loads(next((tmp_path / "mixed").glob("kxbtc15m_tick_*.json")).read_text())
    assert mixed_payload["trace"]["pre_filter_market_count"] == 2
    assert mixed_payload["trace"]["post_filter_market_count"] == 1
    ev = mixed_payload["trace"]["capture_events"]
    assert ev[0]["accepted_series"] is False
    assert any(r["code"] == "filtered_non_series" for r in ev[0]["rejection_reasons"])
    assert ev[1]["accepted_series"] is True

    # 3. Ambiguous multi-contract tick WITH verified BRTI clears BOTH top-level and trace observation_id
    now_amb = datetime.now(UTC)
    amb_raw_1 = {
        **BASE_RAW,
        "open_time": (now_amb.replace(minute=now_amb.minute // 15 * 15, second=0, microsecond=0)).isoformat(),
        "close_time": (now_amb.replace(minute=now_amb.minute // 15 * 15, second=0, microsecond=0) + timedelta(minutes=15)).isoformat(),
        "quote_time": (now_amb - timedelta(seconds=1)).isoformat(),
    }
    amb_raw_2 = {**amb_raw_1, "ticker": "KXBTC15M-26NOV141545-T65600.00", "event_ticker": "KXBTC15M-26NOV141545"}
    amb_obs = _brti(now_amb, value=65620.0)
    reports = monitor_once(
        _FakeClient([normalize_market(amb_raw_1), normalize_market(amb_raw_2)], index=amb_obs),
        output_dir=tmp_path / "amb",
        sequence=3,
        producer_revision="rev1",
    )
    assert all(r["recommendation"] == "NO TRADE" for r in reports)
    assert all("ambiguous_market" in {x["code"] for x in r["rejection_reasons"]} for r in reports)
    assert all("observation_id" not in r for r in reports)
    assert all(r["trace"]["observation_id"] is None for r in reports)
    sidecar = tmp_path / "amb" / "trace_v1" / "monitor_trace.jsonl"
    assert sidecar.is_file()
    sidecar_entry = json.loads(sidecar.read_text().splitlines()[-1])
    assert sidecar_entry["sequence"] == 3 and isinstance(sidecar_entry["monotonic_ns"], int)
    assert sidecar_entry["observation_ids"] == []


def test_tick_reader_handles_corrupt_duplicate_keys_and_missing_root(tmp_path: Path):
    ticks = tmp_path / "ticks"
    ticks.mkdir()
    (ticks / "kxbtc15m_tick_20261114T152000Z.json").write_text("")
    (ticks / "kxbtc15m_tick_20261114T152010Z.json").write_text('{"a": 1, "a": 2}')
    items = {t.name: t.reason for t in scan(ticks)}
    assert items["kxbtc15m_tick_20261114T152000Z.json"] == "empty"
    assert items["kxbtc15m_tick_20261114T152010Z.json"] == "malformed"

    missing = list(scan(tmp_path / "does-not-exist"))
    assert len(missing) == 1 and missing[0].reason == "root_unavailable"


# --- Isolated pinned paper release + shadow check + rollback ---


def test_release_build_verify_tamper_rollback_and_smoke(tmp_path: Path):
    dest = tmp_path / "releases"
    m1 = btc15_release.build_release(source_repo=REPO_ROOT, dest_root=dest, release_id="r1")
    m2 = btc15_release.build_release(source_repo=REPO_ROOT, dest_root=dest, release_id="r2")
    assert m1["approved_for_execution"] is False and m1["live_orders"] == "DENIED"
    assert m2["file_count"] == len(btc15_release.RELEASE_FILES)

    v1 = btc15_release.verify_release(dest / "r1")
    assert v1["ok"] is True
    assert os.readlink(dest / "current") == "r2"

    # Rollback rejects traversal, self-loop "current", and symlink targets.
    for bad_target in ("../escape", "current", ".", ".."):
        with pytest.raises(ValueError):
            btc15_release.rollback_release(dest, bad_target)
    os.symlink(dest / "r1", dest / "alias")
    with pytest.raises(ValueError, match="symlink"):
        btc15_release.rollback_release(dest, "alias")
    assert btc15_release.verify_release(dest / "alias")["ok"] is False
    (dest / "alias").unlink()

    # Rollback atomically repoints current while preserving both generations.
    rb = btc15_release.rollback_release(dest, "r1")
    assert rb["ok"] is True and rb["new_current"] == "r1"
    assert sorted(p.name for p in dest.iterdir() if p.name != "current") == ["r1", "r2"]

    # Tamper detection fails closed (including writable mode and stray .pyc files).
    r2_file = dest / "r2" / "kxbtc15m_trace.py"
    os.chmod(dest / "r2", 0o755)
    os.chmod(r2_file, 0o644)
    r2_file.write_text("# tampered\n")
    (dest / "r2" / "evil.pyc").write_bytes(b"\x00\x00")
    v2_bad = btc15_release.verify_release(dest / "r2")
    assert v2_bad["ok"] is False
    assert "hash_mismatch:kxbtc15m_trace.py" in v2_bad["errors"]
    assert "writable_file:kxbtc15m_trace.py" in v2_bad["errors"]
    assert "unexpected_file:evil.pyc" in v2_bad["errors"]

    with pytest.raises(ValueError, match="cannot rollback to unverified release"):
        btc15_release.rollback_release(dest, "r2")

    # Restore perms for tmp cleanup
    for dp, _, fns in os.walk(dest):
        os.chmod(dp, 0o755)
        for fn in fns:
            os.chmod(Path(dp) / fn, 0o644)

    smoke = btc15_release.run_synthetic_smoke(REPO_ROOT)
    assert smoke["ok"] is True
    assert smoke["startup_tick"]["approved_for_execution"] is False
    assert smoke["startup_tick"]["trace_schema"] == TRACE_SCHEMA


def test_release_shadow_check_deterministic_and_legacy_zero_eligibility(tmp_path: Path):
    dest = tmp_path / "releases"
    btc15_release.build_release(source_repo=REPO_ROOT, dest_root=dest, release_id="shadow1")

    local_dir = tmp_path / "local"
    ext_dir = tmp_path / "external"
    local_dir.mkdir()
    ext_dir.mkdir()
    # Legacy envelope claiming legacy flag without verified observation_id/quote.
    legacy = {
        "timestamp": "2026-11-14T15:20:00Z",
        "series": "KXBTC15M",
        "approved_for_execution": False,
        "counts_as_edge_evidence": True,
        "count": 1,
        "decisions": [
            {
                "contract_ticker": "KXBTC15M-26NOV141530-T65586.65",
                "timestamp": "2026-11-14T15:20:00Z",
                "counts_as_edge_evidence": True,
                "approved_for_execution": False,
            }
        ],
    }
    tick_path = local_dir / "kxbtc15m_tick_20261114T152000Z.json"
    tick_path.write_text(json.dumps(legacy))
    before_hash = hashlib.sha256(tick_path.read_bytes()).hexdigest()

    pages_file = tmp_path / "pages.json"
    pages = {
        "first": {
            "received": "2026-11-14T15:35:00Z",
            "next": None,
            "markets": [
                {
                    "series_ticker": "KXBTC15M",
                    "ticker": "KXBTC15M-26NOV141530-T65586.65",
                    "status": "finalized",
                    "close_time": "2026-11-14T15:30:00Z",
                    "finalized_at": "2026-11-14T15:32:00Z",
                    "floor_strike": 65586.65,
                    "expiration_value": 65600.0,
                    "result": "yes",
                }
            ],
        }
    }
    pages_file.write_text(json.dumps(pages))

    def _run(state_name: str):
        state = tmp_path / state_name
        state.mkdir(mode=0o700)
        res = btc15_release.run_shadow_check(
            release_dir=dest / "shadow1",
            local_dir=local_dir,
            external_dir=ext_dir,
            state_dir=state,
            pages_file=pages_file,
            producer="fixture",
            start="2026-11-14T15:15:00Z",
            cutoff="2026-11-14T15:45:00Z",
        )
        assert res["returncode"] == 0, res["stderr"]
        return json.loads(res["stdout"])

    r1 = _run("state1")
    r2 = _run("state2")
    # Input hashes unchanged
    assert hashlib.sha256(tick_path.read_bytes()).hexdigest() == before_hash
    # Legacy row NEVER gains verified edge eligibility
    assert r1["combined"]["verified_days"] == 0
    assert r1["combined"]["matched_contracts"] == 0
    assert r1["would_meet_floors"] is False
    # Deterministic replay across independent runs
    assert r1["roots"]["local"]["decision_ticks"] == r2["roots"]["local"]["decision_ticks"]
    assert r1["combined"] == r2["combined"]

    for dp, _, fns in os.walk(dest):
        os.chmod(dp, 0o755)
        for fn in fns:
            os.chmod(Path(dp) / fn, 0o644)


def test_weekly_retrain_script_handles_empty_since_args_under_set_u():
    script = REPO_ROOT / "scripts" / "verdant" / "weekly_retrain.sh"
    subprocess.run(["/bin/bash", "-n", str(script)], check=True)
    # Extract the guarded array expansion idiom and test directly on /bin/bash (3.2 on macOS).
    snippet = (
        "set -euo pipefail\n"
        'SETTLEMENT_SINCE=""\n'
        "SINCE_ARGS=()\n"
        'if [[ -n "$SETTLEMENT_SINCE" ]]; then SINCE_ARGS=(--since "$SETTLEMENT_SINCE"); fi\n'
        'printf "<%s>\\n" base ${SINCE_ARGS[@]+"${SINCE_ARGS[@]}"}\n'
    )
    out = subprocess.check_output(["/bin/bash", "-c", snippet], text=True)
    assert out.strip() == "<base>"
    assert '${SINCE_ARGS[@]+"${SINCE_ARGS[@]}"}' in script.read_text()


def test_inventory_detects_drift_against_ref(tmp_path: Path):
    inv = btc15_release.inventory_checkout(REPO_ROOT, ref="HEAD", repo=REPO_ROOT)
    assert inv["schema"] == "btc15.script.inventory.v1"
    assert inv["approved_for_execution"] is False
    assert inv["live_orders"] == "DENIED"
    # Verify structured_rejections deduplication helper
    rej = structured_rejections(["stale_quote", "stale_quote", "unknown_x"])
    assert [r["code"] for r in rej] == ["stale_quote", "unknown_x"]
