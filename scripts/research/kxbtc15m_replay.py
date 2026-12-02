"""Prespecified five-contract paper rules. All prices are dollars per contract."""

import math


def pnl(entry, exit_price, size=5, fee=0.02):
    # Recorded model fee per side, rounded up to a cent per order.
    leg_fee = math.ceil(size * fee * 100 - 1e-10) / 100
    return round(size * (exit_price - entry) - 2 * leg_fee, 4)


def replay(rows, rule, *, delay=1, slip=0, size=5):
    """Use a later sampled quote for every entry and marketable exit."""
    for i, signal in enumerate(rows):
        distance = signal.distance
        if not (0 < abs(distance) <= 20 and signal.tte > 90):
            continue
        side = "yes" if distance > 0 else "no"
        if rule == "velocity" and not distance * signal.v30 > 0:
            continue
        if i + delay >= len(rows):
            return "unfilled", None
        entry = rows[i + delay]
        if entry.ts - signal.ts > 30 * delay or entry.tte <= 60:
            return "unfilled", None
        ask = getattr(entry, side + "_ask") + slip
        if not 0 < ask < 1:
            return "unfilled", None
        for j in range(i + delay + 1, len(rows)):
            tick = rows[j]
            bid = getattr(tick, side + "_bid")
            mark = pnl(ask, bid, size)
            if mark >= 1 or bid <= ask - 0.20 or tick.tte <= 45:
                if j + delay >= len(rows):
                    break
                fill = rows[j + delay]
                exit_bid = getattr(fill, side + "_bid") - slip
                if fill.ts - tick.ts > 30 * delay or not 0 < exit_bid <= 1:
                    break
                return "closed", pnl(ask, exit_bid, size)
        return "missed_exit", None
    return "no_trade", 0.0
