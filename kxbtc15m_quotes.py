"""Strict single-snapshot KXBTC15M prices. No reads, caching or later book joins."""

import re
from datetime import UTC, datetime, timedelta
from decimal import Decimal

MAX_AGE = timedelta(seconds=30)
MAX_SKEW = timedelta(seconds=5)
ONE = Decimal(1)


def utc(value):
    if isinstance(value, str):
        value = datetime.fromisoformat(value)
    if not isinstance(value, datetime) or value.tzinfo is None:
        raise ValueError("missing_time")
    return value.astimezone(UTC)


def positive(value):
    text = format(value, "f") if isinstance(value, Decimal) else str(value)
    if not re.fullmatch(r"(?:[0-9]{1,12}(?:\.[0-9]{1,12})?|\.[0-9]{1,12})", text):
        raise ValueError("invalid_number")
    number = Decimal(text)
    if number <= 0:
        raise ValueError("nonpositive_number")
    return number


def top_of_book(book):
    """Select best unique levels of an embedded fixed-point book, in dollars."""
    fields = {}
    for side in ("yes", "no"):
        levels = book.get(side + "_dollars")
        if not isinstance(levels, list) or not levels:
            raise ValueError("one_sided_book")
        prices = {}
        for pair in levels:
            if not isinstance(pair, list) or len(pair) != 2:
                raise ValueError("invalid_level")
            price, size = map(positive, pair)
            if price >= ONE or price in prices:
                raise ValueError("invalid_level")
            prices[price] = size
        best = max(prices)
        fields[side + "_bid_dollars"] = best
        fields[side + "_bid_size_fp"] = prices[best]
    if fields["yes_bid_dollars"] + fields["no_bid_dollars"] >= ONE:
        raise ValueError("locked_or_crossed")
    return fields


def _price(raw, name):
    dollar = raw.get(name + "_dollars")
    cents = raw.get(name)
    value = positive(dollar) if dollar is not None else None
    if cents is not None:
        converted = positive(cents) / 100
        if value is not None and converted != value:
            raise ValueError("conflicting_units")
        value = converted
    if value is not None and value >= ONE:
        raise ValueError("price_out_of_range")
    return value


def _size(raw, side, opposite):
    # The opposing ask displays the same contracts as this bid.
    sizes = {
        positive(raw[k])
        for k in (side + "_bid_size_fp", opposite + "_ask_size_fp")
        if raw.get(k) is not None
    }
    if len(sizes) != 1:
        raise ValueError("missing_or_conflicting_size")
    return sizes.pop()


def snapshot(raw, ticker, received, now):
    if (
        not isinstance(ticker, str)
        or not re.fullmatch(r"KXBTC15M-[A-Z0-9.-]{1,48}", ticker)
        or raw.get("ticker") != ticker
        or raw.get("series_ticker", "KXBTC15M") != "KXBTC15M"
        or raw.get("status", "active") not in ("open", "active")
    ):
        raise ValueError("invalid_market")
    event = raw.get("event_ticker")
    if event is not None and (
        not isinstance(event, str)
        or not event.startswith("KXBTC15M-")
        or not (ticker == event or ticker.startswith(event + "-"))
    ):
        raise ValueError("event_mismatch")
    try:
        start, end = utc(raw.get("open_time")), utc(raw.get("close_time"))
        observed, received, now = utc(raw.get("quote_time")), utc(received), utc(now)
    except (ValueError, OverflowError) as exc:
        raise ValueError("missing_or_invalid_quote_time") from exc
    if (
        start.minute % 15
        or start.second
        or start.microsecond
        or end - start != timedelta(minutes=15)
        or not start <= observed <= received <= now < end
    ):
        raise ValueError("invalid_quote_window")
    if now - observed > MAX_AGE:
        raise ValueError("stale_quote")

    if "orderbook_fp" in raw:
        if not isinstance(raw["orderbook_fp"], dict):
            raise ValueError("invalid_book")
        book = raw["orderbook_fp"]
        if (
            book.get("ticker", ticker) != ticker
            or book.get("timestamp", raw["quote_time"]) != raw["quote_time"]
        ):
            raise ValueError("book_identity_mismatch")
        levels = top_of_book(book)
        for key, value in levels.items():
            if raw.get(key) is not None and positive(raw[key]) != value:
                raise ValueError("conflicting_book")
        raw = {**raw, **levels}
    y, n = _price(raw, "yes_bid"), _price(raw, "no_bid")
    if y is None or n is None:
        raise ValueError("missing_bid")
    spread = ONE - y - n
    if spread <= 0:
        raise ValueError("locked_or_crossed")
    result = dict(
        ticker=ticker,
        observed=observed.isoformat(),
        received=received.isoformat(),
        spread=float(spread),
        yes_bid=float(y),
        no_bid=float(n),
    )
    for side, other, bid in (("yes", "no", n), ("no", "yes", y)):
        ask = _price(raw, side + "_ask")
        if ask is not None and ask != ONE - bid:
            raise ValueError("conflicting_ask")
        result[side + "_ask"] = float(ONE - bid)
        result[side + "_origin"] = "observed" if ask is not None else "derived"
        result[side + "_bid_size"] = str(_size(raw, side, other))
    return result
