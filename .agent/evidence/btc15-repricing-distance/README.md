# BTC / 15 PR 3 · Repricing and distance

NorthStar issue #57 · December 14, 2026 · Base 42b9007

## Reading the output

Use a stopped [v1 research journal](../btc15-capture-replay/README.md). The CLI opens SQLite read-only. The supplied cutoff needs a timezone and must fall inside the scheduled run.

```sh
python3 kxbtc15m_indicators.py "$PRIVATE_ARCHIVE" --as-of "$UTC_CUTOFF"
```

The JSON includes the run ID, schema, current and previous endpoints. Each feature gives the UTC cutoff, units, validity, value and reason. A null result means unavailable. Zero is a measurement.

- **gap60** subtracts the change in BTC model probability from the change in the YES midpoint. Prices are dollars per dollar of payout. Midpoint and probability are fractions. Changes and the signed gap are percentage points. A 12-point YES rise versus a 4-point model rise gives +8. A 9-point rise versus 3 gives +6. A positive gap leaves both persistence and reversal possible.
- **distance_default** divides index minus target in USD by index times 0.55 times the square root of remaining seconds divided by 31,536,000. A $20 lead is 0.5 expected moves for a $40 denominator and 2 for $10.
- **distance_realized** substitutes annualized trailing volatility. The current index and future samples are excluded from fitting. A missing or zero estimate never silently uses 55%.

## Frozen v1 policy

Use the last available feed observations at the cutoff and exactly 60 seconds earlier. Require journal availability by each cutoff, source no later than receipt, at most 30 seconds of source age and at most five seconds of absolute receipt skew. Do not search backward past an invalid latest sample. Require one contract and an uninterrupted session. Use signed BRTI provenance and a timestamped bilateral book with positive spread. Exchange send time cannot supply missing quote time. The earlier P1 coverage gate serves a different purpose and remains unchanged.

Both endpoints expose available source and receipt times, spread, age, index delivery lag, skew and seconds remaining. Actual receipt lookbacks can differ between feeds. Wide spreads or a delayed index can mimic divergence. The existing BTC settlement model uses the index, target and time left at each cutoff with its default volatility and five-second minimum horizon. No venue quote enters that calculation. Missing quotes can suppress the gap independently of distance.

For realized volatility use up to 300 seconds of earlier verified observations in the current session. Collapse identical source times, reject conflicting duplicates, require four distinct earlier times and reject gaps over 45 seconds including the interval to the current observation. Annualize the sum of squared log returns by actual elapsed seconds between the first and last fitted points. No interpolation or outcome labels enter the estimate. The final minute is flagged. Both distances remain instantaneous approximations and do not account for a partially realized closing average.

## Limits and rollback

Synthetic paths exercise continued moves and reversal. Whether either indicator improves forecasts beyond the existing model is unknown. That requires matched verified outcomes and held-out evaluation. No live archive, outcome study, trial, browser, deployment or trading action was used. The previous P1 miss remains in effect.

Stop invoking this CLI and revert the PR if needed. The local checkpoint is rollback/pre-btc15-repricing-distance. No journal migration, service restart or clock reset is required.

## Validation record

Compilation, CLI help, 25 focused tests, 205 repository tests and staged whitespace checks passed. Two pre-existing datetime deprecation warnings came from pytz and dateutil. The rollover fixture initially assigned the old ticker to the new index. The corrected fixture proves a valid rollover cannot produce a gap. A separate test rejects a mismatched index ticker.

The CLI test verified the archive remained byte-identical. Synthetic tests cover stale and late samples, lag, gaps, missing timestamps, crossed and locked quotes, irregular sampling, repeated observations, conflicting values and a replay compared before and after appending future events. NorthStar review btc15-57-final flagged two module aliases. Direct imports and the full suite verified provider and research resolve correctly. No secret material, network client, write path, new dependency or changes to active decision code were introduced. UI and deployment validation do not apply.
