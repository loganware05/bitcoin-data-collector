"""Standalone opt-in research collector. No browser or observer dependency."""

import argparse
import json
import subprocess
import time
from concurrent.futures import ThreadPoolExecutor
from contextlib import closing
from dataclasses import asdict
from datetime import UTC, datetime, timedelta
from pathlib import Path

from kalshi_client import KalshiClient, KalshiClientConfig, sign_kalshi_request
from kxbtc15m_quotes import positive, utc
from kxbtc15m_research import Book, CONFIG, Journal, SPAN, contract, replay, slot


def now():
    return datetime.now(UTC)


def discover(client, journal, end, clock=now, pause=time.sleep):
    for delay in (1, 2, 0):
        if clock() >= end:
            break
        result = client.fetch_kxbtc15m_markets()
        t = clock()
        if t >= end:
            break
        active = []
        for market in result.markets:
            raw = market.raw
            try:
                active.append(contract(raw, t))
            except (KeyError, ValueError, TypeError, AttributeError):
                journal.append(
                    t,
                    (
                        "expired"
                        if market.close_time and expired(market.close_time, t)
                        else "rejected"
                    ),
                    ticker=market.ticker,
                    close=market.close_time,
                )
        if len(active) == 1:
            journal.append(t, "discover", **active[0])
            return active[0]
        journal.append(t, "missing", candidates=len(active))
        if delay:
            pause(delay)


def expired(close, t):
    try:
        return utc(close) <= t
    except ValueError:
        return False


def connect(client, ticker):
    from websockets.sync.client import connect as open_socket
    from websockets.exceptions import WebSocketException

    path = "/trade-api/ws/v2"
    stamp = str(time.time_ns() // 1000000)
    headers = {
        "KALSHI-ACCESS-KEY": client.api_key_id,
        "KALSHI-ACCESS-TIMESTAMP": stamp,
        "KALSHI-ACCESS-SIGNATURE": sign_kalshi_request(
            client._private_key, timestamp_ms=stamp, method="GET", sign_path=path
        ),
    }
    ws = open_socket(
        "wss://external-api-ws.kalshi.com" + path,
        additional_headers=headers,
        open_timeout=5,
        close_timeout=2,
    )
    try:
        ws.send(
            json.dumps(
                dict(
                    id=1,
                    cmd="subscribe",
                    params=dict(
                        channels=["orderbook_delta", "trade"], market_ticker=ticker
                    ),
                )
            )
        )
    except (OSError, WebSocketException):
        ws.close()
        raise
    return ws


def frame(packet, ticker, t):
    kind = packet["type"]
    if kind == "subscribed":
        return None
    msg = packet["msg"]
    if (
        kind not in ("trade", "orderbook_snapshot", "orderbook_delta")
        or msg["market_ticker"] != ticker
    ):
        raise ValueError("unexpected frame")
    source = (
        datetime.fromtimestamp(msg["ts_ms"] / 1000, UTC) if "ts_ms" in msg else None
    )
    common = dict(
        ticker=ticker,
        sid=packet["sid"],
        seq=packet["seq"],
        sent_ms=packet.get("sending_ts_ms"),
        source=source.isoformat() if source else None,
        lag_s=(t - source).total_seconds() if source else None,
    )
    if kind == "orderbook_snapshot":
        return "snapshot", dict(
            **common, yes=msg["yes_dollars_fp"], no=msg["no_dollars_fp"]
        )
    if kind == "orderbook_delta":
        return "delta", dict(
            **common,
            side=msg["side"],
            price=msg["price_dollars"],
            change=msg["delta_fp"]
        )
    price = positive(msg["yes_price_dollars"])
    side = msg.get("taker_outcome_side") or msg.get("taker_side")
    if (
        not isinstance(msg["trade_id"], str)
        or not msg["trade_id"]
        or price >= 1
        or side not in ("yes", "no")
    ):
        raise ValueError("bad trade")
    return "trade", dict(
        **common,
        venue="kalshi",
        trade_id=msg["trade_id"],
        yes=str(price),
        size=str(positive(msg["count_fp"])),
        side=side,
        active_source=bool(source and slot(t) <= source <= t)
    )


def session(ws, market, client, journal, pool, clock=now):
    ticker = market["ticker"]
    close = utc(market["close_time"])
    book = Book()
    connected = previous = next_sample = clock()
    pending = None
    trade_cursor = None
    while True:
        t = clock()
        if t >= close or (t - previous).total_seconds() > 10:
            journal.append(
                t, "sleep" if (t - previous).total_seconds() > 10 else "rollover"
            )
            return
        if (t - (book.received or connected)).total_seconds() > 30:
            journal.append(t, "disconnect", reason="book_timeout")
            return
        if pending and pending.done():
            quote = pending.result()
            journal.append(t, "index", ticker=ticker, quote=asdict(quote))
            pending = None
        if not pending and t >= next_sample:
            pending = pool.submit(client.fetch_cf_brti_observation)
            next_sample = t + timedelta(seconds=CONFIG["cadence_s"])
        previous = t
        try:
            raw = ws.recv(timeout=1)
        except TimeoutError:
            continue
        t = clock()
        if t >= close or (t - previous).total_seconds() > 10:
            journal.append(
                t, "sleep" if (t - previous).total_seconds() > 10 else "rollover"
            )
            return
        event = frame(json.loads(raw), ticker, t)
        if not event:
            continue
        kind, data = event
        if kind == "trade":
            cursor = (data["sid"], data["seq"])
            if trade_cursor and cursor != (trade_cursor[0], trade_cursor[1] + 1):
                journal.append(
                    t, "trade_gap", ticker=ticker, previous=trade_cursor, current=cursor
                )
            trade_cursor = cursor
        else:
            try:
                book.apply(kind, data, t)
            except (ValueError, KeyError, TypeError):
                journal.append(
                    t,
                    "gap",
                    ticker=ticker,
                    previous=book.seq,
                    seq=data["seq"],
                    sid=data["sid"],
                )
                return
        journal.append(t, kind, **data)


def collect(client, journal):
    from websockets.exceptions import WebSocketException

    end = journal.start + SPAN
    if not journal.start <= now() < end:
        raise ValueError("outside scheduled trial")
    journal.append(now(), "restart")
    with ThreadPoolExecutor(max_workers=1) as pool:
        while now() < end:
            market = discover(client, journal, end)
            if not market:
                time.sleep(10)
                continue
            try:
                with connect(client, market["ticker"]) as ws:
                    session(
                        ws,
                        market,
                        client,
                        journal,
                        pool,
                    )
            except (
                OSError,
                WebSocketException,
                ValueError,
                KeyError,
                TypeError,
                OverflowError,
            ) as exc:
                journal.append(now(), "disconnect", reason=type(exc).__name__)
            if now() < utc(market["close_time"]):
                time.sleep(2)
    journal.append(now(), "end")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    modes = parser.add_subparsers(dest="mode", required=True)
    read = modes.add_parser("replay")
    read.add_argument("file", type=Path)
    read.add_argument("--as-of", type=utc, required=True)
    write = modes.add_parser("capture")
    write.add_argument("file", type=Path)
    write.add_argument("--start", type=utc, required=True)
    write.add_argument("--enable-research", action="store_true", required=True)
    args = parser.parse_args()
    if args.mode == "replay":
        with closing(Journal(args.file)) as journal:
            print(json.dumps(replay(journal, args.as_of), sort_keys=True))
        return
    root = Path(__file__).resolve().parent
    if args.file.resolve().is_relative_to(root) or args.file.is_symlink():
        parser.error("use a private archive outside this checkout")
    sha = subprocess.check_output(
        ["git", "rev-parse", "HEAD"], cwd=root, text=True
    ).strip()
    client = KalshiClient(KalshiClientConfig(timeout_s=4, max_retries=1))
    if not client.authenticated:
        parser.error("signed read credentials required")
    with closing(Journal(args.file, args.start, sha, True)) as journal:
        collect(client, journal)


if __name__ == "__main__":
    main()
