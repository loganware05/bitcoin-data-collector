"""Read-only finalized-page settlement input adapter for KXBTC15M (stdlib-only).

Strict parsing, byte-cap, and retry/cursor patterns adapted from MIT-licensed
`kalshi_toolbox/paper/capture.py` in `ryanfrigo/kalshi-ai-trading-bot`.
Never submits orders, never writes production label files, and never synthesizes
`finalized_at` from fetch time.
"""

from __future__ import annotations

import hashlib
import json
import math
import os
import re
import stat
import time
from collections.abc import Callable
from dataclasses import dataclass, field
from datetime import UTC, datetime
from http.client import HTTPException, HTTPSConnection
from pathlib import Path
from typing import Any
from urllib.parse import urlencode

from kxbtc15m_label_history import Harvest
from kxbtc15m_market_evidence import MAX_UNITS, dollar_units, validate_settlement_payout
from kxbtc15m_quotes import positive, utc

SERIES = "KXBTC15M"
DEFAULT_API_HOST = "api.elections.kalshi.com"
ALLOWED_API_HOSTS = frozenset({"api.elections.kalshi.com", "external-api.kalshi.com"})
MAX_PAGE_BYTES = 2 * 1024 * 1024  # 2 MiB hard cap per API page
MAX_CURSOR_LENGTH = 512
_TICKER_RE = re.compile(r"KXBTC15M-[A-Z0-9.-]{1,48}")
_CAPTURE_ID_RE = re.compile(r"[A-Za-z0-9._-]{1,64}")


def _now_utc() -> datetime:
    return datetime.now(UTC)


def _reject_duplicate_keys(pairs: list[tuple[str, Any]]) -> dict[str, Any]:
    obj: dict[str, Any] = {}
    for key, value in pairs:
        if key in obj:
            raise ValueError(f"duplicate_json_key:{key}")
        obj[key] = value
    return obj


def _reject_constant(token: str) -> Any:
    raise ValueError(f"nonfinite_json_constant:{token}")


def _parse_finite_float(text: str) -> float:
    val = float(text)
    if not math.isfinite(val):
        raise ValueError("nonfinite_json_number")
    return val


def parse_strict_json(raw_bytes: bytes, *, max_bytes: int = MAX_PAGE_BYTES) -> dict[str, Any]:
    """Decode JSON strictly: byte cap, UTF-8, dict root, no duplicate keys, no NaN/Inf."""
    if not isinstance(raw_bytes, (bytes, bytearray)):
        raise ValueError("invalid_response_bytes")
    if len(raw_bytes) > max_bytes:
        raise ValueError("response_too_large")
    if not raw_bytes:
        raise ValueError("empty_response")
    try:
        data = json.loads(
            raw_bytes.decode("utf-8"),
            object_pairs_hook=_reject_duplicate_keys,
            parse_float=_parse_finite_float,
            parse_constant=_reject_constant,
        )
    except (UnicodeDecodeError, json.JSONDecodeError, RecursionError) as exc:
        raise ValueError(f"invalid_json:{exc}") from exc
    if not isinstance(data, dict):
        raise ValueError("response_root_not_object")
    return data


def normalize_finalized_market(
    raw: Any,
    received_utc: str | datetime,
) -> tuple[dict[str, Any] | None, str | None]:
    """Validate and normalize one finalized binary KXBTC15M market row.

    Returns `(normalized_row, None)` on success or `(None, reason_code)` on rejection.
    Never synthesizes missing `finalized_at` from `received_utc`.
    """
    if not isinstance(raw, dict):
        return None, "market_not_object"
    ticker = raw.get("ticker")
    if not isinstance(ticker, str) or not _TICKER_RE.fullmatch(ticker):
        return None, "invalid_ticker"
    if raw.get("series_ticker") != SERIES:
        return None, "wrong_series"
    status = raw.get("status")
    if not isinstance(status, str) or status.strip().lower() != "finalized":
        return None, "not_finalized"
    if raw.get("is_provisional") not in (None, False):
        return None, "provisional_market"

    result = raw.get("result")
    if not isinstance(result, str) or result.strip().lower() not in ("yes", "no"):
        return None, "invalid_result"
    result_norm = result.strip().lower()

    if raw.get("finalized_at") is None:
        return None, "missing_finalized_at"
    try:
        received = utc(received_utc)
        close_dt = utc(raw.get("close_time"))
        finalized_dt = utc(raw.get("finalized_at"))
    except (ValueError, TypeError, OverflowError):
        return None, "invalid_timestamp"

    if not close_dt <= finalized_dt <= received:
        return None, "invalid_finalization_window"

    try:
        strike = positive(raw.get("floor_strike"))
        exp_value = positive(raw.get("expiration_value"))
    except (ValueError, TypeError):
        return None, "invalid_strike_or_expiration"

    expected_result = "yes" if exp_value >= strike else "no"
    if result_norm != expected_result:
        return None, "result_value_mismatch"

    normalized_settlement_value: str | None = None
    if "settlement_value_dollars" in raw and raw["settlement_value_dollars"] is not None:
        payout = validate_settlement_payout("YES", result_norm, raw["settlement_value_dollars"], "finalized")
        if payout is None:
            return None, "settlement_value_mismatch"
        units = dollar_units(raw["settlement_value_dollars"])
        normalized_settlement_value = f"{units // MAX_UNITS}.{units % MAX_UNITS:04d}"

    normalized = {
        "series_ticker": SERIES,
        "ticker": ticker,
        "status": "finalized",
        "close_time": close_dt.isoformat(),
        "finalized_at": finalized_dt.isoformat(),
        "floor_strike": format(strike.normalize(), "f"),
        "expiration_value": format(exp_value.normalize(), "f"),
        "result": result_norm,
    }
    if normalized_settlement_value is not None:
        normalized["settlement_value_dollars"] = normalized_settlement_value
    return normalized, None


def _retry_after_seconds(headers: dict[str, str] | None, fallback: float, max_backoff: float) -> float:
    if not headers:
        return min(fallback, max_backoff)
    for k, v in headers.items():
        if k.lower() == "retry-after":
            try:
                parsed = float(str(v).strip())
            except ValueError:
                break
            if math.isfinite(parsed) and parsed >= 0:
                return min(parsed, max_backoff)
            break
    return min(fallback, max_backoff)


@dataclass(frozen=True)
class CapturedPage:
    page_index: int
    cursor_in: str | None
    cursor_out: str | None
    received_utc: str
    sha256: str
    byte_length: int
    status_code: int
    attempts: int
    markets: list[dict[str, Any]]
    accepted_count: int
    rejected_count: int
    rejection_counts: dict[str, int] = field(default_factory=dict)


@dataclass(frozen=True)
class PageCaptureResult:
    state: str  # exhausted | page_limit | repeated_cursor | partial | empty | request_failed | invalid_response
    pages: list[CapturedPage]
    rows: list[tuple[dict[str, Any], str, str]]  # (raw_market, received_utc, page_sha256)
    normalized_rows: list[tuple[dict[str, Any], str, str]]
    rejected_rows: list[tuple[str, str, str]]  # (reason, received_utc, page_sha256)
    total_attempts: int
    errors: list[str]
    started_utc: str
    completed_utc: str

    def to_harvest(self) -> Harvest:
        """Adapt cleanly to merged `kxbtc15m_label_history.Harvest`."""
        return Harvest(
            rows=[(m, received) for m, received, _ in self.normalized_rows],
            state=self.state,
        )


def _sha256_bytes(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def fetch_finalized_pages(
    transport: Callable[[str | None, int], tuple[int, bytes, dict[str, str] | None]],
    *,
    max_pages: int = 10,
    max_retries: int = 3,
    base_backoff_s: float = 0.5,
    max_backoff_s: float = 16.0,
    max_bytes: int = MAX_PAGE_BYTES,
    now_fn: Callable[[], datetime] = _now_utc,
    sleep_fn: Callable[[float], None] = time.sleep,
) -> PageCaptureResult:
    """Walk finalized market pages with bounded retries, cursor checks, and strict parsing."""
    if max_pages < 1 or max_retries < 1:
        raise ValueError("max_pages and max_retries must be >= 1")
    started = utc(now_fn()).isoformat()
    seen_cursors: set[str] = set()
    cursor: str | None = None
    pages: list[CapturedPage] = []
    rows: list[tuple[dict[str, Any], str, str]] = []
    normalized_rows: list[tuple[dict[str, Any], str, str]] = []
    rejected_rows: list[tuple[str, str, str]] = []
    errors: list[str] = []
    total_attempts = 0
    state = "page_limit"

    for page_index in range(max_pages):
        response: tuple[int, bytes, dict[str, str] | None] | None = None
        attempts = 0
        page_error: str | None = None
        for attempt in range(1, max_retries + 1):
            attempts = attempt
            total_attempts += 1
            try:
                status_code, raw_bytes, headers = transport(cursor, attempt)
            except (OSError, TimeoutError, HTTPException) as exc:
                page_error = f"transport_error:{type(exc).__name__}"
                if attempt < max_retries:
                    delay = min(base_backoff_s * (2 ** (attempt - 1)), max_backoff_s)
                    sleep_fn(delay)
                    continue
                break

            if status_code == 429 or 500 <= status_code <= 599:
                page_error = f"http_{status_code}"
                if attempt < max_retries:
                    backoff = min(base_backoff_s * (2 ** (attempt - 1)), max_backoff_s)
                    delay = _retry_after_seconds(headers, backoff, max_backoff_s) if status_code == 429 else backoff
                    sleep_fn(delay)
                    continue
                break

            if status_code != 200:
                page_error = f"http_{status_code}"
                break

            response = (status_code, raw_bytes, headers)
            page_error = None
            break

        if response is None:
            if page_error:
                errors.append(f"page_{page_index}:{page_error}")
            state = "partial" if pages else "request_failed"
            break

        status_code, raw_bytes, _ = response
        received = utc(now_fn()).isoformat()
        digest = _sha256_bytes(raw_bytes)
        try:
            payload = parse_strict_json(raw_bytes, max_bytes=max_bytes)
        except ValueError as exc:
            errors.append(f"page_{page_index}:{exc}")
            state = "partial" if pages else "invalid_response"
            break

        markets = payload.get("markets")
        if not isinstance(markets, list) or not all(isinstance(m, dict) for m in markets):
            errors.append(f"page_{page_index}:invalid_markets_field")
            state = "partial" if pages else "invalid_response"
            break

        raw_next = payload["cursor"] if payload.get("cursor") is not None else payload.get("next")
        if raw_next is None or raw_next == "":
            next_cursor: str | None = None
        elif isinstance(raw_next, str) and len(raw_next) <= MAX_CURSOR_LENGTH:
            next_cursor = raw_next
        else:
            errors.append(f"page_{page_index}:invalid_cursor")
            state = "partial" if pages else "invalid_response"
            break

        if not markets:
            state = "partial" if (pages or next_cursor is not None) else "empty"
            if next_cursor is not None:
                errors.append(f"page_{page_index}:empty_page_with_cursor")
            break

        rej_counts: dict[str, int] = {}
        accepted = 0
        rejected = 0
        for market in markets:
            rows.append((market, received, digest))
            norm, reason = normalize_finalized_market(market, received)
            if norm is not None:
                normalized_rows.append((norm, received, digest))
                accepted += 1
            else:
                reason_code = reason or "rejected"
                rejected_rows.append((reason_code, received, digest))
                rej_counts[reason_code] = rej_counts.get(reason_code, 0) + 1
                rejected += 1

        pages.append(
            CapturedPage(
                page_index=page_index,
                cursor_in=cursor,
                cursor_out=next_cursor,
                received_utc=received,
                sha256=digest,
                byte_length=len(raw_bytes),
                status_code=status_code,
                attempts=attempts,
                markets=markets,
                accepted_count=accepted,
                rejected_count=rejected,
                rejection_counts=rej_counts,
            )
        )

        if next_cursor is None:
            state = "exhausted"
            break
        if next_cursor in seen_cursors or (cursor is not None and next_cursor == cursor):
            errors.append(f"page_{page_index}:repeated_cursor")
            state = "repeated_cursor"
            break
        seen_cursors.add(next_cursor)
        cursor = next_cursor

    completed = utc(now_fn()).isoformat()
    return PageCaptureResult(
        state=state,
        pages=pages,
        rows=rows,
        normalized_rows=normalized_rows,
        rejected_rows=rejected_rows,
        total_attempts=total_attempts,
        errors=errors,
        started_utc=started,
        completed_utc=completed,
    )


class ReadOnlyKalshiPageTransport:
    """Anonymous GET-only public finalized-market page transport (zero order paths)."""

    def __init__(
        self,
        *,
        host: str = DEFAULT_API_HOST,
        series_ticker: str = SERIES,
        limit: int = 200,
        timeout_s: float = 10.0,
        max_bytes: int = MAX_PAGE_BYTES,
    ) -> None:
        if host not in ALLOWED_API_HOSTS:
            raise ValueError(f"disallowed_host:{host}")
        if series_ticker != SERIES:
            raise ValueError("series_must_be_KXBTC15M")
        if not math.isfinite(float(timeout_s)) or float(timeout_s) <= 0:
            raise ValueError("invalid_timeout")
        if int(max_bytes) <= 0:
            raise ValueError("invalid_max_bytes")
        self.host = host
        self.series_ticker = series_ticker
        self.limit = max(1, min(int(limit), 1000))
        self.timeout_s = float(timeout_s)
        self.max_bytes = int(max_bytes)

    def __call__(self, cursor: str | None, attempt: int) -> tuple[int, bytes, dict[str, str]]:
        params: dict[str, str | int] = {
            "series_ticker": self.series_ticker,
            "status": "finalized",
            "limit": self.limit,
        }
        if cursor is not None:
            if not isinstance(cursor, str) or len(cursor) > MAX_CURSOR_LENGTH:
                raise ValueError("invalid_cursor")
            params["cursor"] = cursor
        path = "/trade-api/v2/markets?" + urlencode(params)
        conn = HTTPSConnection(self.host, timeout=self.timeout_s)
        try:
            conn.request(
                "GET",
                path,
                headers={"Accept": "application/json", "User-Agent": "NorthStar-BTC15-Paper/1"},
            )
            resp = conn.getresponse()
            raw = resp.read(self.max_bytes + 1)
            headers = {k: v for k, v in resp.getheaders()}
            return int(resp.status), raw, headers
        finally:
            conn.close()


def _check_private_dir(path: Path, *, create: bool) -> None:
    if create:
        path.mkdir(mode=0o700, parents=True, exist_ok=True)
    if path.is_symlink() or not path.exists() or path.resolve() != path.absolute():
        raise ValueError("unsafe_archive_dir")
    st = os.lstat(path)
    if not stat.S_ISDIR(st.st_mode) or st.st_uid != os.getuid() or st.st_mode & 0o077:
        raise ValueError("private_archive_dir_required")


def _read_private_bounded(path: Path, *, max_bytes: int = MAX_PAGE_BYTES) -> bytes:
    fd = os.open(path, os.O_RDONLY | os.O_NOFOLLOW)
    with os.fdopen(fd, "rb") as stream:
        info = os.fstat(fd)
        if (
            not stat.S_ISREG(info.st_mode)
            or info.st_uid != os.getuid()
            or info.st_nlink != 1
            or info.st_mode & 0o077
        ):
            raise ValueError(f"unsafe_archive_file:{path.name}")
        data = stream.read(max_bytes + 1)
    if len(data) > max_bytes:
        raise ValueError("response_too_large")
    return data


def _write_immutable_file(path: Path, data: bytes) -> bool:
    """Create file atomically with O_EXCL | O_NOFOLLOW (0o600). Returns True if newly written."""
    try:
        fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW, 0o600)
    except FileExistsError:
        existing = _read_private_bounded(path, max_bytes=max(MAX_PAGE_BYTES, len(data)))
        if existing != data:
            raise ValueError(f"immutable_conflict:{path.name}")
        return False
    with os.fdopen(fd, "wb") as stream:
        stream.write(data)
        stream.flush()
        os.fsync(fd)
    return True


def _validate_capture_id(capture_id: str) -> None:
    if not isinstance(capture_id, str) or not _CAPTURE_ID_RE.fullmatch(capture_id):
        raise ValueError(f"invalid_capture_id:{capture_id!r}")


def write_receipt_archive(
    archive_dir: Path,
    capture: PageCaptureResult,
    *,
    capture_id: str,
) -> dict[str, Any]:
    """Persist captured pages immutably with SHA-256 digests, completion marker, and append-only receipts."""
    _validate_capture_id(capture_id)
    _check_private_dir(archive_dir, create=True)
    pages_dir = archive_dir / "pages"
    _check_private_dir(pages_dir, create=True)

    page_refs: list[dict[str, Any]] = []
    written = 0
    for page in capture.pages:
        canonical_bytes = json.dumps(
            {
                "markets": page.markets,
                "cursor": page.cursor_out,
                "received": page.received_utc,
            },
            sort_keys=True,
            allow_nan=False,
            separators=(",", ":"),
        ).encode("utf-8")
        stored_digest = _sha256_bytes(canonical_bytes)
        if _write_immutable_file(pages_dir / f"{stored_digest}.json", canonical_bytes):
            written += 1
        page_refs.append(
            {
                "page_index": page.page_index,
                "cursor_in": page.cursor_in,
                "cursor_out": page.cursor_out,
                "received_utc": page.received_utc,
                "source_sha256": page.sha256,
                "stored_sha256": stored_digest,
                "byte_length": page.byte_length,
                "status_code": page.status_code,
                "attempts": page.attempts,
                "accepted_count": page.accepted_count,
                "rejected_count": page.rejected_count,
                "rejection_counts": page.rejection_counts,
            }
        )

    receipt_line = {
        "schema": "btc15.settlement.receipt.v1",
        "capture_id": capture_id,
        "state": capture.state,
        "started_utc": capture.started_utc,
        "completed_utc": capture.completed_utc,
        "total_attempts": capture.total_attempts,
        "pages_count": len(page_refs),
        "raw_row_count": len(capture.rows),
        "accepted_row_count": len(capture.normalized_rows),
        "rejected_row_count": len(capture.rejected_rows),
        "errors": list(capture.errors),
        "pages": page_refs,
        "approved_for_execution": False,
    }

    # Write immutable completion marker FIRST so a conflicting/duplicate capture_id
    # never mutates or duplicates lines in the append-only receipts.jsonl log.
    marker_path = archive_dir / f"completion_{capture_id}.json"
    marker_created = _write_immutable_file(
        marker_path,
        json.dumps(receipt_line, indent=2, sort_keys=True, allow_nan=False).encode("utf-8") + b"\n",
    )

    if marker_created:
        receipts_path = archive_dir / "receipts.jsonl"
        fd = os.open(receipts_path, os.O_WRONLY | os.O_APPEND | os.O_CREAT | os.O_NOFOLLOW, 0o600)
        with os.fdopen(fd, "ab") as stream:
            info = os.fstat(fd)
            if (
                not stat.S_ISREG(info.st_mode)
                or info.st_uid != os.getuid()
                or info.st_nlink != 1
                or info.st_mode & 0o077
            ):
                raise ValueError("unsafe_receipts_log")
            stream.write(json.dumps(receipt_line, sort_keys=True, allow_nan=False).encode("utf-8") + b"\n")
            stream.flush()
            os.fsync(fd)
    return {
        "capture_id": capture_id,
        "state": capture.state,
        "pages_written": written,
        "marker_path": str(marker_path),
        "marker_created": marker_created,
        "approved_for_execution": False,
    }


def load_receipt_archive(archive_dir: Path, capture_id: str) -> PageCaptureResult:
    """Load and SHA-256 verify an archived finalized-page capture offline without mutating disk."""
    _validate_capture_id(capture_id)
    _check_private_dir(archive_dir, create=False)
    pages_dir = archive_dir / "pages"
    _check_private_dir(pages_dir, create=False)

    marker_path = archive_dir / f"completion_{capture_id}.json"
    if marker_path.is_symlink() or not marker_path.is_file():
        raise FileNotFoundError(f"missing_completion_marker:{capture_id}")
    marker = parse_strict_json(_read_private_bounded(marker_path))
    if marker.get("schema") != "btc15.settlement.receipt.v1":
        raise ValueError("bad_completion_marker_schema")
    if marker.get("capture_id") != capture_id:
        raise ValueError("capture_id_mismatch")
    if marker.get("approved_for_execution") is not False:
        raise ValueError("execution_flag_not_false")
    refs = marker.get("pages")
    if not isinstance(refs, list):
        raise ValueError("invalid_marker_pages")

    pages: list[CapturedPage] = []
    rows: list[tuple[dict[str, Any], str, str]] = []
    normalized_rows: list[tuple[dict[str, Any], str, str]] = []
    rejected_rows: list[tuple[str, str, str]] = []

    for ref in refs:
        if not isinstance(ref, dict):
            raise ValueError("invalid_page_ref")
        stored_digest = ref.get("stored_sha256")
        if not isinstance(stored_digest, str) or not re.fullmatch(r"[0-9a-f]{64}", stored_digest):
            raise ValueError("invalid_page_digest")
        page_path = pages_dir / f"{stored_digest}.json"
        if page_path.is_symlink() or not page_path.is_file():
            raise FileNotFoundError(f"missing_page:{stored_digest}")
        raw = _read_private_bounded(page_path)
        if _sha256_bytes(raw) != stored_digest:
            raise ValueError(f"page_hash_mismatch:{stored_digest}")
        payload = parse_strict_json(raw)
        markets = payload.get("markets")
        if not isinstance(markets, list) or not all(isinstance(m, dict) for m in markets):
            raise ValueError("invalid_archived_markets")
        # Trust the SHA-256-verified page file over any mutable marker metadata.
        if payload.get("received") != ref.get("received_utc"):
            raise ValueError("marker_received_mismatch")
        if payload.get("cursor") != ref.get("cursor_out"):
            raise ValueError("marker_cursor_mismatch")
        received = payload["received"]
        for m in markets:
            rows.append((m, received, stored_digest))
            norm, reason = normalize_finalized_market(m, received)
            if norm is not None:
                normalized_rows.append((norm, received, stored_digest))
            else:
                rejected_rows.append((reason or "rejected", received, stored_digest))
        pages.append(
            CapturedPage(
                page_index=ref["page_index"],
                cursor_in=ref["cursor_in"],
                cursor_out=payload.get("cursor"),
                received_utc=received,
                sha256=ref["source_sha256"],
                byte_length=ref["byte_length"],
                status_code=ref["status_code"],
                attempts=ref["attempts"],
                markets=markets,
                accepted_count=ref["accepted_count"],
                rejected_count=ref["rejected_count"],
                rejection_counts=ref.get("rejection_counts", {}),
            )
        )

    if len(pages) != marker.get("pages_count") or len(rows) != marker.get("raw_row_count"):
        raise ValueError("marker_count_mismatch")

    return PageCaptureResult(
        state=str(marker["state"]),
        pages=pages,
        rows=rows,
        normalized_rows=normalized_rows,
        rejected_rows=rejected_rows,
        total_attempts=int(marker["total_attempts"]),
        errors=list(marker.get("errors", [])),
        started_utc=str(marker["started_utc"]),
        completed_utc=str(marker["completed_utc"]),
    )


__all__ = [
    "SERIES",
    "DEFAULT_API_HOST",
    "ALLOWED_API_HOSTS",
    "MAX_PAGE_BYTES",
    "CapturedPage",
    "PageCaptureResult",
    "ReadOnlyKalshiPageTransport",
    "parse_strict_json",
    "normalize_finalized_market",
    "fetch_finalized_pages",
    "write_receipt_archive",
    "load_receipt_archive",
]
