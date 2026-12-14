# BTC / 15 capture and replay · NorthStar #55

**Trial on hold.** The Captain approved PR 2 implementation on December 14, 2026. The prior [P1 packet](../kxbtc15m-depth/CAPTAIN_PACKET.md) remains controlling. Historical data cannot establish continuous coverage. No backtest, fill guarantee or trading conclusion follows.

## Operating boundary

Install requirements.txt and requirements-btc15-research.txt with Python 3.12. Offline replay needs no credentials and opens an existing journal read-only. Use a stopped writer and an explicit UTC cutoff, for example

```sh
python3 kxbtc15m_capture.py replay "$PRIVATE_ARCHIVE" --as-of "$UTC_CUTOFF"
```

Only after separate trial authorization, prepare an awake host, a clean commit, an owner-only local directory outside source control, existing read credentials and an aligned UTC quarter-hour start. The standalone command is

```sh
python3 kxbtc15m_capture.py capture "$PRIVATE_ARCHIVE" --start "$UTC_START" --enable-research
```

Start inside the scheduled 48 hours. Restart with the same file, start, commit and settings. A restart clears the book. Earlier unavailable windows stay missing. One writer holds the SQLite lock. Preserve the file and any SQLite recovery files together after interruption. A backwards wall clock stops writes. No launch agent or service is installed.

## Protocol and units

The existing REST adapters provide market discovery and independently timestamped signed BRTI in USD. Discovery checks the active series and exact UTC interval at receipt, tries three times with one and two second waits, then records missing coverage and backs off ten seconds. The [authenticated connection](https://docs.kalshi.com/getting_started/quick_start_websockets) subscribes only to [book updates](https://docs.kalshi.com/websockets/orderbook-updates) and [public prints](https://docs.kalshi.com/websockets/public-trades). This improves on bounded display requests but has no historical gap repair. Live entitlement, message shape, latency, disk throughput and host uptime remain untested.

SQLite run metadata stores v1, run ID, Git SHA, configuration hash, start, schedule and live mode. Events use row order, UTC receipt and a JSON payload. Discovery records the ticker, open, close, target USD and supplied comparator. Prices are dollars per dollar of payout and quantities are contracts. Snapshot and delta bids use decimal fixed point. Unknown source time stays null. Exchange send time is Unix milliseconds, lag and skew are seconds. Trade identity is Kalshi plus trade ID. A trade sequence gap leaves flow unknown. Archive contents are private. There is no raw header or credential logging.

Replay reads only events received through the cutoff. A snapshot establishes the book. A sequence break, invalid level, disconnect, sleep or rollover invalidates it. No index sample from an invalid book crosses recovery. A silent book ages out of current depth after five seconds and forces reconnection after 30 seconds. The last historical pair is labeled with its own time. The index is requested every 15 seconds independently of socket reads. Preserve source, actual index receipt and subsequent journal availability separately.

## P1 interpretation

The denominator is 192 scheduled UTC windows. A covered window has at least one verified pair. Missing lists elapsed uncovered windows. Each verified index may pair once with a book received zero to five seconds later. The bilateral fraction uses all timely pairs, including one-sided and crossed failures. Unknown coverage is excluded from that fraction and reported separately. Five-contract VWAP uses existing depth math and can be null even for bilateral quotes. A complete live archive needs an end marker, at least 183 covered windows and at least 95% bilateral pairs. Incomplete and offline runs return null for passes. These thresholds only assess coverage. Streaming and earlier REST sampling differ.

## Rollback

Stop the standalone process, preserve archives privately and revert the PR if needed. The base checkpoint is 0400039, tagged locally as rollback/pre-btc15-capture-replay. No migration, observer restart or clock reset is required.

## Offline validation · December 14, 2026

Compilation, CLI help, 13 targeted tests, all 180 repository tests and staged whitespace checks passed. Two existing datetime deprecation warnings came from pytz and dateutil. A first suite failure exposed a pending index crossing invalid book state. The fix excludes that sample and clears pending observations on invalid deltas. Boundary fixtures cover 182/183 windows, 189/190 bilateral out of 200, interrupted runs, receipt cutoffs, stale tickers, DST, reconnect state and sleep.

NorthStar review btc15-55-recheck confirmed the broad cleanup handler was removed. Its five import warnings for BRTI_DETAIL, SPAN, STEP, capture and utc were static-index false positives verified by direct Python imports and test execution. Security inspection confirmed a fixed TLS destination, signed GET, subscription-only payload, explicit capture flag, private file mode and no persisted auth headers. No UI, deployment or live transport test was applicable to this offline change.
