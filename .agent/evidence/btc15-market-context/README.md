# BTC / 15 market context · NorthStar #59

PR 4 · December 14, 2026 · Base 944158c

## Offline use

Use a stopped [v1 archive](../btc15-capture-replay/README.md). The existing PR 3 command is unchanged. This separate reader returns its report plus four observations under `context_v1`. Omit the optional evidence file to use journal data alone. Repeat `--disable` with closing, flow, liquidity or vwap to switch features off individually.

```sh
python3 kxbtc15m_context.py "$PRIVATE_ARCHIVE" --as-of "$UTC_CUTOFF"
python3 kxbtc15m_context.py "$PRIVATE_ARCHIVE" --as-of "$UTC_CUTOFF" \
  --evidence "$PRIVATE_JSON" --disable vwap
```

Each feature reports its timestamp, units, value, validity and reason. A null value is unavailable. Supplemental evidence must come from an independently checked source. The reader checks consistency and timing. It cannot authenticate a local JSON file, prove entitlement or establish that an operator's coverage assertion is true. Keep private inputs outside Git. No live trial was run.

## Supplemental JSON v1

The object contains integer `version` 1, the journal's `run_id`, and a `records` array. Every record has `kind`, `ticker` and timezone-aware ISO `received`. All other times use the same format. Records after the cutoff are ignored. Rules and coverage records require `verified` true and a nonempty `reference` to retained evidence. Use one rule record per contract and one coverage record per stream per cutoff. The [synthetic fixtures](../../../tests/test_btc15_context.py) show each shape.

| Kind | Additional fields |
|---|---|
| rules | index BRTI, weights equal, rounding none, comparator greater or greater_or_equal matching discovery, target_usd, close_time and grid of ordered unique final-minute source instants |
| brti | source, value in USD, original true, verified true. One original benchmark value per due grid instant |
| kalshi_coverage | start exactly 60 seconds earlier, through and received equal to cutoff, complete true, count of distinct prints, sid and first_seq |
| coinbase_coverage | start equal to contract open, through and received equal to cutoff, complete true, product BTC-USD, count of distinct prints, first_id |
| coinbase | product BTC-USD, integer trade_id, source, price in USD, btc quantity and maker buy or sell |

## Interpretation and limits

**Closing.** [Kalshi's overview](https://help.kalshi.com/en/articles/13823838-crypto-markets) describes the two averaging windows. Contract-specific rules, cadence and rounding still require verification. The calculation only supports an explicit equal-weight grid without rounding. No cadence is inferred. Sparse polling cannot substitute for original grid samples. With k of N observations, the equality boundary is (N × target − observed sum) / (N − k). A strict greater comparator requires exceeding that boundary. At zero observations the boundary equals the target. At completion await settlement. A half-window average of $65,010 against $65,000 requires $64,990 for equality. The signed index gap uses only the verified PR 3 index when available. No settlement probability is inferred.

**Flow.** Use [Kalshi initiating outcome sides](https://docs.kalshi.com/websockets/public-trades) from the journal. In the source-time interval (cutoff − 60 seconds, cutoff], 75 YES versus 25 NO contracts gives +0.5. Require an uninterrupted subscription, a matching count and consecutive sequences after deduplication. A zero denominator is unknown. The nearest-rank 95th percentile is descriptive and uses only earlier same-contract prints available by the window start. It can be unstable with sparse history. Size cannot identify a trader.

**Liquidity.** Value is spread in dollars per $1 payout. Top bid imbalance uses displayed YES minus NO contracts divided by their sum. The existing five-contract ask VWAP returns null for thin sides. Restored ask size counts opposing bid additions capped by preceding depletion at the same price in the trailing 60 receipt seconds. A replacement snapshot resets this history. The measure includes cancellations and gives no fill guarantee.

**VWAP.** Weight BTC-USD prices by BTC quantity from contract open through cutoff. Require consecutive trade IDs, a matching count and no conflicting duplicates. [Coinbase Exchange matches](https://docs.cdp.coinbase.com/exchange/websocket-feed/channels) may be dropped. Maker sells are aggressive buys. A trade arriving across the one-minute slope cutoff invalidates the result. Slope is the change from the anchored average one minute earlier, when available. Crossing volume counts the quantity of prints that reach or pass the target from either side. Spot is the last observed trade, with its age reported. No candles or settlement proxy are used.

## Rollback

Stop using the optional CLI or revert the PR. The local checkpoint is rollback/pre-btc15-market-context. No archive migration, observer change, deployment or clock reset is needed.

## Validation record

Compilation, CLI help, staged whitespace checks, 22 focused tests and all 227 repository tests passed. Two existing dependency warnings concern deprecated datetime calls in pytz and dateutil. The CLI test confirmed a byte-identical journal after replay. The fixtures cover the equality boundary, missing and revised samples, interrupted flow, coverage timing, prior-only percentiles, opposing replenishment, thin depth, late spot prints, duplicates, rollover and independent switches.

NorthStar review btc15-59-final flagged the three aliases ctx, provider and research. Direct imports and the passing tests confirm these were static-index false positives. Security inspection found no new network calls, credentials, archive writes or dependencies. No UI or deployment checks apply. No empirical prediction, fill or settlement results are claimed.
