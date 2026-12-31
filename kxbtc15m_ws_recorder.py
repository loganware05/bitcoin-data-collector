"""Sequenced Kalshi WebSocket v2 order-book recorder for BTC15 (Stage 4, stdlib-only).

Protocol & reconnect invariants modeled on MIT-licensed `kalshi_toolbox/clients/kalshi_ws.py`
in `ryanfrigo/kalshi-ai-trading-bot` (read-only market-data channels only: `orderbook_delta`,
`ticker` — zero `fill`/private-order channels, zero order placement).

Writes ordered snapshot, delta, ticker, gap, and reset events into the Stage 3
UTC-partitioned local spool (`kxbtc15m_spool`). Supports `tapered_deci_cent`
(`0.0010` tick) pricing in exact integer ten-thousandths of a dollar.
"""

from __future__ import annotations

import copy
import math
import re
from collections.abc import Iterable
from dataclasses import dataclass, field
from datetime import UTC, datetime
from decimal import Decimal, InvalidOperation
from pathlib import Path
from typing import Any

from kxbtc15m_market_evidence import MAX_UNITS, dollar_units
from kxbtc15m_quotes import utc
from kxbtc15m_spool import append_record
from kxbtc15m_trace import sanitize_clock_offset

WS_EVENT_SCHEMA = "btc15.ws.book.v1"
WS_PATH = "/trade-api/ws/v2"
ALLOWED_WS_HOSTS = frozenset({"api.elections.kalshi.com", "external-api.kalshi.com"})
ALLOWED_CHANNELS = frozenset({"orderbook_delta", "ticker"})
_TICKER_RE = re.compile(r"KXBTC15M-[A-Z0-9][A-Z0-9.-]{0,47}")
_MAX_QTY_ABS = Decimal("1000000000")
_MAX_HISTORY_PER_TICKER = 2000
_MAX_1S_HISTORY_PER_TICKER = 3600

WS_RECONNECT_POLICY: dict[str, float] = {
    "initial_backoff_s": 1.0,
    "max_backoff_s": 60.0,
    "multiplier": 2.0,
    "snapshot_timeout_s": 5.0,
    "recv_timeout_s": 30.0,
    "ping_interval_s": 10.0,
    "ping_timeout_s": 10.0,
}


def validate_ws_subscription(
    host: str,
    channels: Iterable[str],
    tickers: Iterable[str],
) -> None:
    """Restrict subscriptions strictly to public read-only KXBTC15M market-data channels."""
    if host not in ALLOWED_WS_HOSTS:
        raise ValueError(f"disallowed_ws_host:{host}")
    ch_list = list(channels)
    tk_list = list(tickers)
    if not ch_list or any(ch not in ALLOWED_CHANNELS for ch in ch_list):
        raise ValueError(f"disallowed_ws_channel:{ch_list}")
    if not tk_list or any(not isinstance(t, str) or not _TICKER_RE.fullmatch(t) for t in tk_list):
        raise ValueError("invalid_kxbtc15m_tickers")


def _parse_decimal(value: Any, *, allow_negative: bool = False) -> Decimal:
    if isinstance(value, bool) or type(value) not in (str, int, float, Decimal):
        raise ValueError("invalid_size")
    if isinstance(value, float) and not math.isfinite(value):
        raise ValueError("invalid_size")
    try:
        dec = value if isinstance(value, Decimal) else Decimal(str(value).strip())
    except InvalidOperation as exc:
        raise ValueError("invalid_size") from exc
    if not dec.is_finite() or abs(dec) > _MAX_QTY_ABS:
        raise ValueError("invalid_size")
    if not allow_negative and dec < 0:
        raise ValueError("negative_size")
    return dec


def _sanitize_scalar(value: Any) -> Any:
    if value is None or isinstance(value, (bool, int)):
        return value
    if isinstance(value, float):
        return value if math.isfinite(value) else None
    if isinstance(value, str):
        return value[:64]
    return None


def _parse_price_units(msg: dict[str, Any]) -> int:
    dollar_units_val: int | None = None
    cents_units_val: int | None = None
    if msg.get("price_dollars") is not None:
        dollar_units_val = dollar_units(msg["price_dollars"])
    if msg.get("price") is not None:
        cents = msg["price"]
        if type(cents) is not int or not 1 <= cents <= 99:
            raise ValueError("invalid_price_cents")
        cents_units_val = cents * 100
    if dollar_units_val is not None and cents_units_val is not None and dollar_units_val != cents_units_val:
        raise ValueError("conflicting_price_units")
    units = dollar_units_val if dollar_units_val is not None else cents_units_val
    if units is None:
        raise ValueError("missing_price")
    if not 0 < units < MAX_UNITS:
        raise ValueError("price_out_of_range")
    return units


def _parse_delta(msg: dict[str, Any]) -> Decimal:
    has_fp = "delta_fp" in msg and msg["delta_fp"] is not None
    has_legacy = "delta" in msg and msg["delta"] is not None
    if not has_fp and not has_legacy:
        raise ValueError("missing_delta")
    fp_val = _parse_decimal(msg["delta_fp"], allow_negative=True) if has_fp else None
    leg_val = _parse_decimal(msg["delta"], allow_negative=True) if has_legacy else None
    if fp_val is not None and leg_val is not None and fp_val != leg_val:
        raise ValueError("conflicting_delta_fields")
    return fp_val if fp_val is not None else leg_val  # type: ignore[return-value]


@dataclass
class _SidBook:
    sid: int
    ticker: str
    last_seq: int | None = None
    has_baseline: bool = False
    awaiting_snapshot: bool = True
    yes_bids: dict[int, Decimal] = field(default_factory=dict)
    no_bids: dict[int, Decimal] = field(default_factory=dict)
    last_event_utc: str | None = None
    gap_count: int = 0
    reset_count: int = 0

    def top_of_book(self) -> dict[str, Any]:
        yes_best = max(self.yes_bids) if self.yes_bids else None
        no_best = max(self.no_bids) if self.no_bids else None
        yes_ask = (MAX_UNITS - no_best) if no_best is not None else None
        no_ask = (MAX_UNITS - yes_best) if yes_best is not None else None
        spread_units = (
            (MAX_UNITS - yes_best - no_best)
            if (yes_best is not None and no_best is not None)
            else None
        )
        return {
            "yes_bid_units": yes_best,
            "no_bid_units": no_best,
            "yes_ask_units": yes_ask,
            "no_ask_units": no_ask,
            "spread_units": spread_units,
            "yes_bid_size": str(self.yes_bids[yes_best]) if yes_best is not None else None,
            "no_bid_size": str(self.no_bids[no_best]) if no_best is not None else None,
        }

    def snapshot_copy(self, *, received_utc: str, event_kind: str) -> dict[str, Any]:
        return {
            "ticker": self.ticker,
            "sid": self.sid,
            "seq": self.last_seq,
            "event_kind": event_kind,
            "received_utc": received_utc,
            "has_baseline": self.has_baseline,
            "awaiting_snapshot": self.awaiting_snapshot,
            "yes_bids": [[u, str(q)] for u, q in sorted(self.yes_bids.items(), reverse=True)],
            "no_bids": [[u, str(q)] for u, q in sorted(self.no_bids.items(), reverse=True)],
            "top": self.top_of_book(),
        }


def _check_not_crossed(yes_bids: dict[int, Decimal], no_bids: dict[int, Decimal]) -> bool:
    if not yes_bids or not no_bids:
        return True
    return max(yes_bids) + max(no_bids) < MAX_UNITS


def _parse_level_list(raw_levels: Any, *, fixed_dollars: bool) -> dict[int, Decimal]:
    if raw_levels is None:
        return {}
    if not isinstance(raw_levels, list):
        raise ValueError("invalid_levels")
    seen_prices: set[int] = set()
    out: dict[int, Decimal] = {}
    for pair in raw_levels:
        if not isinstance(pair, list) or len(pair) != 2:
            raise ValueError("invalid_level_pair")
        raw_p, raw_q = pair
        if fixed_dollars:
            units = dollar_units(raw_p)
        else:
            if type(raw_p) is not int or not 1 <= raw_p <= 99:
                raise ValueError("invalid_price_cents")
            units = raw_p * 100
        if not 0 < units < MAX_UNITS:
            raise ValueError("price_out_of_range")
        if units in seen_prices:
            raise ValueError("duplicate_price_level")
        seen_prices.add(units)
        qty = _parse_decimal(raw_q, allow_negative=False)
        if qty == 0:
            continue
        out[units] = qty
    return out


_MIN_EPOCH_S = 1_577_836_800  # 2020-01-01T00:00:00Z
_MIN_EPOCH_MS = _MIN_EPOCH_S * 1000
_KNOWN_SNAPSHOT_KEYS = frozenset(
    {
        "market_ticker",
        "market_id",
        "clock",
        "ts",
        "ts_ms",
        "time",
        "yes_dollars_fp",
        "no_dollars_fp",
        "yes_dollars",
        "no_dollars",
        "yes",
        "no",
    }
)
_SIDE_TOKEN_RE = re.compile(r"(?:^|_)(yes|no|bid|bids|ask|asks|level|levels|book|offers|sides)(?:$|_)", re.I)


def _sanitize_numeric_str(value: Any) -> Any:
    if isinstance(value, str):
        s = value.strip()
        if s.lower() in {"nan", "+nan", "-nan", "inf", "+inf", "-inf", "infinity", "+infinity", "-infinity"}:
            return None
        return s[:64]
    return _sanitize_scalar(value)


def _extract_source_ts_utc(msg: dict[str, Any], frame: dict[str, Any] | None = None) -> str | None:
    """Extract highest-precision source timestamp (ms-accurate `ts_ms`/`time` preferred)."""
    candidates: list[tuple[Any, str]] = [
        (msg.get("ts_ms"), "ms"),
        (msg.get("time"), "iso"),
        (msg.get("ts"), "s_or_ms"),
        (frame.get("sending_ts_ms") if isinstance(frame, dict) else None, "ms"),
    ]
    for raw_ts, mode in candidates:
        if raw_ts is None or isinstance(raw_ts, bool):
            continue
        try:
            if mode == "ms":
                if type(raw_ts) not in (int, float) or not math.isfinite(raw_ts) or raw_ts < _MIN_EPOCH_MS:
                    continue
                return datetime.fromtimestamp(raw_ts / 1000, UTC).isoformat()
            if mode == "s_or_ms" and type(raw_ts) in (int, float):
                if not math.isfinite(raw_ts):
                    continue
                if raw_ts >= _MIN_EPOCH_MS:
                    return datetime.fromtimestamp(raw_ts / 1000, UTC).isoformat()
                if raw_ts >= _MIN_EPOCH_S:
                    return datetime.fromtimestamp(raw_ts, UTC).isoformat()
                continue
            dt = utc(raw_ts)
            if dt.timestamp() < _MIN_EPOCH_S:
                continue
            return dt.isoformat()
        except (ValueError, TypeError, OverflowError, OSError):
            continue
    return None


def _parse_snapshot_levels(msg: dict[str, Any]) -> tuple[dict[int, Decimal], dict[int, Decimal]]:
    """Parse snapshot book levels from `_dollars_fp`, `_dollars`, or legacy cents fields."""
    # Reject unrecognized side/book keys even when one valid side key is present.
    unknown_side_keys = [
        k for k in msg if isinstance(k, str) and k not in _KNOWN_SNAPSHOT_KEYS and _SIDE_TOKEN_RE.search(k)
    ]
    if unknown_side_keys:
        raise ValueError("missing_snapshot_levels")

    parsed_variants: list[tuple[dict[int, Decimal], dict[int, Decimal]]] = []
    if "yes_dollars_fp" in msg or "no_dollars_fp" in msg:
        parsed_variants.append(
            (
                _parse_level_list(msg.get("yes_dollars_fp"), fixed_dollars=True),
                _parse_level_list(msg.get("no_dollars_fp"), fixed_dollars=True),
            )
        )
    if "yes_dollars" in msg or "no_dollars" in msg:
        parsed_variants.append(
            (
                _parse_level_list(msg.get("yes_dollars"), fixed_dollars=True),
                _parse_level_list(msg.get("no_dollars"), fixed_dollars=True),
            )
        )
    if "yes" in msg or "no" in msg:
        parsed_variants.append(
            (
                _parse_level_list(msg.get("yes"), fixed_dollars=False),
                _parse_level_list(msg.get("no"), fixed_dollars=False),
            )
        )
    if not parsed_variants:
        # Kalshi WS v2 omits empty side arrays on a genuinely empty book (non-empty market_id + clock >= 0).
        mid = msg.get("market_id")
        clk = msg.get("clock")
        if isinstance(mid, str) and mid.strip() and type(clk) is int and clk >= 0:
            return {}, {}
        raise ValueError("missing_snapshot_levels")
    yes_bids, no_bids = parsed_variants[0]
    for alt_yes, alt_no in parsed_variants[1:]:
        if alt_yes != yes_bids or alt_no != no_bids:
            raise ValueError("conflicting_snapshot_units")
    return yes_bids, no_bids


class BookStreamProcessor:
    """Deterministic Kalshi WS v2 stream processor with strict sequence-gap & reset tracking."""

    def __init__(
        self,
        *,
        max_history_per_ticker: int = _MAX_HISTORY_PER_TICKER,
        max_1s_history_per_ticker: int = _MAX_1S_HISTORY_PER_TICKER,
    ) -> None:
        self._books: dict[int, _SidBook] = {}
        self._history: dict[str, list[dict[str, Any]]] = {}
        self._history_1s: dict[str, list[dict[str, Any]]] = {}
        self._last_received: datetime | None = None
        self._max_history = max(1, int(max_history_per_ticker))
        self._max_history_1s = max(1, int(max_1s_history_per_ticker))
        self.events_processed: int = 0
        self.gaps_detected: int = 0
        self.resets_recorded: int = 0
        self.rejected_frames: int = 0

    def reset_sid(self, sid: int) -> None:
        """Forget a subscription ID after an explicit unsubscribe so reused `sid` resets seq."""
        if type(sid) is int and sid >= 0:
            self._books.pop(sid, None)

    def evict_ticker(self, ticker: str) -> None:
        """Evict expired/unsubscribed ticker state to keep sustained collector memory bounded."""
        self._history.pop(ticker, None)
        self._history_1s.pop(ticker, None)
        for sid in [s for s, book in self._books.items() if book.ticker == ticker]:
            self._books.pop(sid, None)

    def _append_history(self, ticker: str, entry: dict[str, Any]) -> None:
        buf = self._history.setdefault(ticker, [])
        buf.append(entry)
        if len(buf) > self._max_history:
            del buf[: len(buf) - self._max_history]

        # Maintain a causal 1s downsampled ring buffer (first entry per UTC second,
        # plus forced entries on snapshot/invalidation so breaks are never masked).
        buf_1s = self._history_1s.setdefault(ticker, [])
        event_kind = entry.get("event_kind")
        force = event_kind != "orderbook_delta" or not entry.get("has_baseline")
        if force or not buf_1s:
            buf_1s.append(entry)
        else:
            prev_sec = int(utc(buf_1s[-1]["received_utc"]).timestamp())
            cur_sec = int(utc(entry["received_utc"]).timestamp())
            if cur_sec > prev_sec:
                buf_1s.append(entry)
        if len(buf_1s) > self._max_history_1s:
            del buf_1s[: len(buf_1s) - self._max_history_1s]

    def _record_event(
        self,
        *,
        event_kind: str,
        received_utc: str,
        ticker: str | None = None,
        sid: int | None = None,
        seq: int | None = None,
        source_ts_utc: str | None = None,
        clock_offset_s: float | None = None,
        baseline_established: bool = False,
        resubscribe_required: bool = False,
        reason: str | None = None,
        detail: dict[str, Any] | None = None,
    ) -> dict[str, Any]:
        clean_offset = sanitize_clock_offset(clock_offset_s)
        return {
            "schema": WS_EVENT_SCHEMA,
            "event_kind": event_kind,
            "ticker": ticker,
            "sid": sid,
            "seq": seq,
            "received_utc": received_utc,
            "source_ts_utc": source_ts_utc,
            "clock_offset_s": clean_offset,
            "clock_valid": clean_offset is not None,
            "baseline_established": baseline_established,
            "resubscribe_required": resubscribe_required,
            "reason": reason,
            "detail": detail or {},
            "approved_for_execution": False,
        }

    def process_frame(
        self,
        frame: Any,
        *,
        received_utc: str | datetime,
        clock_offset_s: float | None = None,
    ) -> dict[str, Any]:
        """Process one decoded WS v2 frame and return an ordered, spool-ready event record."""
        self.events_processed += 1
        rec_dt = utc(received_utc)
        rec_iso = rec_dt.isoformat()
        if self._last_received is not None and rec_dt < self._last_received:
            self.rejected_frames += 1
            return self._record_event(
                event_kind="rejected_frame",
                received_utc=rec_iso,
                clock_offset_s=clock_offset_s,
                reason="out_of_order_receipt",
            )
        self._last_received = rec_dt

        if not isinstance(frame, dict):
            self.rejected_frames += 1
            return self._record_event(
                event_kind="rejected_frame",
                received_utc=rec_iso,
                clock_offset_s=clock_offset_s,
                reason="frame_not_object",
            )

        msg_type = frame.get("type")
        msg = frame.get("msg")
        if msg_type == "connection_reset":
            self.resets_recorded += 1
            self._books.clear()
            for ticker in list(self._history):
                self._append_history(
                    ticker,
                    {
                        "ticker": ticker,
                        "event_kind": "connection_reset",
                        "received_utc": rec_iso,
                        "has_baseline": False,
                        "awaiting_snapshot": True,
                        "seq": None,
                        "yes_bids": [],
                        "no_bids": [],
                        "top": {},
                    },
                )
            return self._record_event(
                event_kind="connection_reset",
                received_utc=rec_iso,
                clock_offset_s=clock_offset_s,
                resubscribe_required=True,
                reason="connection_reset",
            )

        if msg_type == "missing_monitor_marker":
            ticker = frame.get("ticker")
            valid_ticker = ticker if (isinstance(ticker, str) and _TICKER_RE.fullmatch(ticker)) else None
            if valid_ticker is not None:
                for b in list(self._books.values()):
                    if b.ticker == valid_ticker:
                        self._invalidate_book(b, rec_iso, "missing_monitor_marker", clock_offset_s, None)
                if valid_ticker in self._history:
                    self._append_history(
                        valid_ticker,
                        {
                            "ticker": valid_ticker,
                            "event_kind": "missing_monitor_marker",
                            "received_utc": rec_iso,
                            "has_baseline": False,
                            "awaiting_snapshot": True,
                            "seq": None,
                            "yes_bids": [],
                            "no_bids": [],
                            "top": {},
                        },
                    )
            return self._record_event(
                event_kind="missing_monitor_marker",
                received_utc=rec_iso,
                ticker=valid_ticker,
                clock_offset_s=clock_offset_s,
                resubscribe_required=True,
                reason="monitor_gap",
            )

        if msg_type in ("orderbook_snapshot", "orderbook_delta"):
            return self._handle_book_message(msg_type, frame, msg, rec_iso, clock_offset_s)

        if msg_type == "ticker":
            return self._handle_ticker(msg, rec_iso, clock_offset_s, frame=frame)

        self.rejected_frames += 1
        safe_type = str(msg_type)[:48]
        return self._record_event(
            event_kind="rejected_frame",
            received_utc=rec_iso,
            clock_offset_s=clock_offset_s,
            reason=f"unsupported_type:{safe_type}",
        )

    def _invalidate_book(
        self,
        book: _SidBook,
        rec_iso: str,
        reason: str,
        clock_offset_s: float | None,
        seq: int | None,
    ) -> dict[str, Any]:
        book.has_baseline = False
        book.awaiting_snapshot = True
        book.yes_bids.clear()
        book.no_bids.clear()
        book.reset_count += 1
        self.resets_recorded += 1
        self._append_history(book.ticker, book.snapshot_copy(received_utc=rec_iso, event_kind=reason))
        return self._record_event(
            event_kind=reason,
            received_utc=rec_iso,
            ticker=book.ticker,
            sid=book.sid,
            seq=seq,
            clock_offset_s=clock_offset_s,
            resubscribe_required=True,
            reason=reason,
        )

    def _handle_book_message(
        self,
        msg_type: str,
        frame: dict[str, Any],
        msg: Any,
        rec_iso: str,
        clock_offset_s: float | None,
    ) -> dict[str, Any]:
        sid = frame.get("sid")
        seq = frame.get("seq")
        if type(sid) is not int or sid < 0 or type(seq) is not int or seq < 0 or not isinstance(msg, dict):
            self.rejected_frames += 1
            return self._record_event(
                event_kind="rejected_frame",
                received_utc=rec_iso,
                clock_offset_s=clock_offset_s,
                reason="invalid_book_envelope",
            )
        ticker = msg.get("market_ticker")
        if not isinstance(ticker, str) or not _TICKER_RE.fullmatch(ticker):
            self.rejected_frames += 1
            return self._record_event(
                event_kind="rejected_frame",
                received_utc=rec_iso,
                sid=sid,
                seq=seq,
                clock_offset_s=clock_offset_s,
                reason="invalid_ticker",
            )

        if msg_type == "orderbook_snapshot":
            existing = self._books.get(sid)
            if existing is not None:
                if existing.ticker != ticker:
                    self._invalidate_book(existing, rec_iso, "ticker_switched", clock_offset_s, seq)
                elif existing.last_seq is not None and seq <= existing.last_seq:
                    self.rejected_frames += 1
                    return self._invalidate_book(existing, rec_iso, "stale_snapshot_seq", clock_offset_s, seq)
            try:
                yes_bids, no_bids = _parse_snapshot_levels(msg)
            except ValueError as exc:
                self.rejected_frames += 1
                if existing is not None:
                    self._invalidate_book(existing, rec_iso, "invalid_snapshot", clock_offset_s, seq)
                return self._record_event(
                    event_kind="rejected_frame",
                    received_utc=rec_iso,
                    ticker=ticker,
                    sid=sid,
                    seq=seq,
                    clock_offset_s=clock_offset_s,
                    resubscribe_required=True,
                    reason=str(exc),
                )
            if not _check_not_crossed(yes_bids, no_bids):
                self.rejected_frames += 1
                target = _SidBook(sid=sid, ticker=ticker)
                self._books[sid] = target
                return self._invalidate_book(target, rec_iso, "crossed_book", clock_offset_s, seq)

            book = _SidBook(
                sid=sid,
                ticker=ticker,
                last_seq=seq,
                has_baseline=True,
                awaiting_snapshot=False,
                yes_bids=yes_bids,
                no_bids=no_bids,
                last_event_utc=rec_iso,
            )
            self._books[sid] = book
            snap = book.snapshot_copy(received_utc=rec_iso, event_kind="orderbook_snapshot")
            self._append_history(ticker, snap)
            return self._record_event(
                event_kind="orderbook_snapshot",
                received_utc=rec_iso,
                ticker=ticker,
                sid=sid,
                seq=seq,
                source_ts_utc=_extract_source_ts_utc(msg, frame),
                clock_offset_s=clock_offset_s,
                baseline_established=True,
                detail={"top": snap["top"], "yes_levels": len(yes_bids), "no_levels": len(no_bids)},
            )

        # orderbook_delta
        book = self._books.get(sid)
        if book is None or not book.has_baseline or book.awaiting_snapshot:
            self.gaps_detected += 1
            if book is None:
                book = _SidBook(sid=sid, ticker=ticker)
                self._books[sid] = book
            return self._invalidate_book(book, rec_iso, "delta_before_snapshot", clock_offset_s, seq)

        if book.ticker != ticker:
            self.rejected_frames += 1
            return self._invalidate_book(book, rec_iso, "ticker_mismatch", clock_offset_s, seq)

        expected_seq = (book.last_seq or 0) + 1
        if seq != expected_seq:
            self.gaps_detected += 1
            book.gap_count += 1
            ev = self._invalidate_book(book, rec_iso, "sequence_gap", clock_offset_s, seq)
            ev["detail"] = {"expected_seq": expected_seq, "received_seq": seq}
            return ev

        side = msg.get("side")
        if side not in ("yes", "no"):
            self.rejected_frames += 1
            return self._invalidate_book(book, rec_iso, "invalid_side", clock_offset_s, seq)

        try:
            units = _parse_price_units(msg)
            delta = _parse_delta(msg)
        except ValueError:
            self.rejected_frames += 1
            return self._invalidate_book(book, rec_iso, "invalid_delta", clock_offset_s, seq)

        ladder = book.yes_bids if side == "yes" else book.no_bids
        new_qty = ladder.get(units, Decimal(0)) + delta
        if new_qty < 0:
            self.rejected_frames += 1
            return self._invalidate_book(book, rec_iso, "negative_level_size", clock_offset_s, seq)
        if new_qty == 0:
            ladder.pop(units, None)
        else:
            ladder[units] = new_qty

        if not _check_not_crossed(book.yes_bids, book.no_bids):
            self.rejected_frames += 1
            return self._invalidate_book(book, rec_iso, "crossed_book", clock_offset_s, seq)

        book.last_seq = seq
        book.last_event_utc = rec_iso
        snap = book.snapshot_copy(received_utc=rec_iso, event_kind="orderbook_delta")
        self._append_history(ticker, snap)
        return self._record_event(
            event_kind="orderbook_delta",
            received_utc=rec_iso,
            ticker=ticker,
            sid=sid,
            seq=seq,
            source_ts_utc=_extract_source_ts_utc(msg, frame),
            clock_offset_s=clock_offset_s,
            baseline_established=True,
            detail={
                "side": side,
                "price_units": units,
                "delta": str(delta),
                "resulting_size": str(new_qty),
                "top": snap["top"],
            },
        )

    def _handle_ticker(
        self,
        msg: Any,
        rec_iso: str,
        clock_offset_s: float | None,
        *,
        frame: dict[str, Any] | None = None,
    ) -> dict[str, Any]:
        if not isinstance(msg, dict):
            self.rejected_frames += 1
            return self._record_event(
                event_kind="rejected_frame",
                received_utc=rec_iso,
                clock_offset_s=clock_offset_s,
                reason="invalid_ticker_msg",
            )
        ticker = msg.get("market_ticker")
        if not isinstance(ticker, str) or not _TICKER_RE.fullmatch(ticker):
            self.rejected_frames += 1
            return self._record_event(
                event_kind="rejected_frame",
                received_utc=rec_iso,
                clock_offset_s=clock_offset_s,
                reason="invalid_ticker",
            )
        source_ts = _extract_source_ts_utc(msg, frame)
        ev_sid = frame.get("sid") if isinstance(frame, dict) else None
        ev_seq = frame.get("seq") if isinstance(frame, dict) else None
        return self._record_event(
            event_kind="ticker",
            received_utc=rec_iso,
            ticker=ticker,
            sid=ev_sid if (type(ev_sid) is int and ev_sid >= 0) else None,
            seq=ev_seq if (type(ev_seq) is int and ev_seq >= 0) else None,
            source_ts_utc=source_ts,
            clock_offset_s=clock_offset_s,
            detail={
                "price_dollars": _sanitize_numeric_str(msg.get("price_dollars")),
                "yes_bid_dollars": _sanitize_numeric_str(msg.get("yes_bid_dollars")),
                "yes_ask_dollars": _sanitize_numeric_str(msg.get("yes_ask_dollars")),
                "no_bid_dollars": _sanitize_numeric_str(msg.get("no_bid_dollars")),
                "no_ask_dollars": _sanitize_numeric_str(msg.get("no_ask_dollars")),
                "yes_bid_size_fp": _sanitize_numeric_str(msg.get("yes_bid_size_fp")),
                "yes_ask_size_fp": _sanitize_numeric_str(msg.get("yes_ask_size_fp")),
                "last_trade_size_fp": _sanitize_numeric_str(msg.get("last_trade_size_fp")),
                "volume_fp": _sanitize_numeric_str(msg.get("volume_fp")),
                "open_interest_fp": _sanitize_numeric_str(msg.get("open_interest_fp")),
                "dollar_volume": _sanitize_scalar(msg.get("dollar_volume")),
                "dollar_open_interest": _sanitize_scalar(msg.get("dollar_open_interest")),
            },
        )

    def book_at_or_before(self, ticker: str, at_ts: str | datetime) -> dict[str, Any] | None:
        """Return copy of latest continuous book state at or before `at_ts`, or None if broken.

        Consults exact history first; falls back to the causal 1s downsampled ring buffer
        only when `at_ts` predates the exact history window.
        """
        cutoff = utc(at_ts)
        exact_buf = self._history.get(ticker, [])
        chosen: dict[str, Any] | None = None
        for entry in exact_buf:
            if utc(entry["received_utc"]) <= cutoff:
                chosen = entry
        if chosen is None and exact_buf and cutoff < utc(exact_buf[0]["received_utc"]):
            for entry in self._history_1s.get(ticker, []):
                if utc(entry["received_utc"]) <= cutoff:
                    chosen = entry
        if chosen is None or not chosen.get("has_baseline"):
            return None
        return copy.deepcopy(chosen)

    def estimate_fill(
        self,
        ticker: str,
        side: str,
        quantity: float | Decimal,
        *,
        at_ts: str | datetime,
    ) -> dict[str, Any]:
        """Estimate displayed fillability & VWAP on `side` ('YES'/'NO') using opposing bids."""
        if side not in ("YES", "NO"):
            raise ValueError("side_must_be_YES_or_NO")
        qty_needed = _parse_decimal(quantity, allow_negative=False)
        if qty_needed <= 0:
            raise ValueError("quantity_must_be_positive")
        state = self.book_at_or_before(ticker, at_ts)
        if state is None:
            return {
                "fillable": False,
                "reason": "no_continuous_baseline",
                "filled_qty": "0",
                "vwap_dollars": None,
                "levels_used": 0,
                "seq": None,
            }
        opp_bids = state["no_bids"] if side == "YES" else state["yes_bids"]
        remaining = qty_needed
        cost_units = Decimal(0)
        levels_used = 0
        for bid_units, raw_avail in opp_bids:
            avail = Decimal(raw_avail)
            ask_units = MAX_UNITS - int(bid_units)
            take = min(remaining, avail)
            cost_units += take * ask_units
            remaining -= take
            levels_used += 1
            if remaining <= 0:
                break
        filled = qty_needed - remaining
        vwap = (cost_units / (filled * Decimal(MAX_UNITS))) if filled > 0 else None
        return {
            "fillable": remaining <= 0,
            "reason": "ok" if remaining <= 0 else "insufficient_depth",
            "filled_qty": str(filled),
            "vwap_dollars": round(float(vwap), 6) if vwap is not None else None,
            "levels_used": levels_used,
            "seq": state["seq"],
            "book_received_utc": state["received_utc"],
        }


def record_frame_to_spool(
    processor: BookStreamProcessor,
    spool_dir: Path,
    frame: Any,
    *,
    received_utc: str | datetime,
    clock_offset_s: float | None = None,
    min_free_bytes: int = 512 * 1024 * 1024,
) -> dict[str, Any]:
    """Process one WS v2 frame and persist the ordered event into the Stage 3 spool."""
    event = processor.process_frame(frame, received_utc=received_utc, clock_offset_s=clock_offset_s)
    append_record(spool_dir, event, recorded_at=received_utc, min_free_bytes=min_free_bytes)
    return event


__all__ = [
    "WS_EVENT_SCHEMA",
    "WS_PATH",
    "ALLOWED_WS_HOSTS",
    "ALLOWED_CHANNELS",
    "WS_RECONNECT_POLICY",
    "validate_ws_subscription",
    "BookStreamProcessor",
    "record_frame_to_spool",
]
