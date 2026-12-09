# Captain packet · December 9, 2026

The $1 net early-exit objective failed for both registered rules. The scorer found usable verified quotes in 604 of 672 scheduled markets. It retained all 68 missing markets in the denominator. Keep live execution denied.

| Rule and scenario | $1 hits / 672 | Known misses | No trade | Unfilled | Missed exits | Closed | Closed losses | Net on closed positions | Worst closed | Realized drawdown | Upper hit bound |
|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| distance base | 179 (26.6%) | 411 | 122 | 12 | 14 | 456 | 262 | −$138.17 | −$3.24 | $150.39 | 38.8% |
| distance stress | 137 (20.4%) | 456 | 122 | 17 | 11 | 454 | 269 | −$192.67 | −$3.13 | $197.23 | 32.1% |
| distance one contract | 0 (0.0%) | 595 | 122 | 12 | 9 | 461 | 296 | −$21.03 | −$0.65 | $24.42 | 11.5% |
| velocity base | 159 (23.7%) | 438 | 242 | 5 | 7 | 350 | 180 | −$52.23 | −$2.79 | $61.88 | 34.8% |
| velocity stress | 111 (16.5%) | 482 | 242 | 6 | 11 | 345 | 195 | −$118.81 | −$3.87 | $128.05 | 28.3% |
| velocity one contract | 0 (0.0%) | 593 | 242 | 5 | 11 | 346 | 211 | −$8.66 | −$0.56 | $12.88 | 11.8% |

Base uses five contracts. Stress uses a two-sample delay and one cent of adverse slippage on each leg. The one-contract scenario changes size. All three charge two cents per contract per leg. Unresolved exits and missing windows have unknown outcomes. The upper bound assigns a success to every unknown. Recorded bids and asks lack verified size and exchange-origin age, so execution and P&L are hypothetical.

## BTC distance and velocity

| Predictor comparison | Held-out observations | Baseline RMSE | With velocity |
|---|---:|---:|---:|
| Next sampled tick | 24,603 | 7.467¢ | 7.255¢ |
| Final minute | 1,333 | 9.478¢ | 9.663¢ |
| Next market opening | 502 | 4.145¢ | 4.130¢ |

Market-weighted frequency of a 45–55¢ YES midpoint when BTC was within $20 of target varied with the time remaining.

- Final minute · 3.2% over 90 markets with qualifying observations.
- One to five minutes · 20.1% over 183 markets with qualifying observations.
- More than five minutes · 52.5% over 468 markets with qualifying observations.

## Settlement

The staged label snapshot matched 14 of 604 observed contracts. A later public finalized snapshot matched 604 of 604. The two snapshots produced identical early-exit results.

| Source and settlement return | Observations | CPCV reject rate | DSR | Diagnostic pass |
|---|---:|---:|---:|
| all · win/loss per tick | 6319 | 93.3% | 1.0000 | False |
| all · after cost, first entry per contract | 581 | 33.3% | 0.9998 | True |
| verified · win/loss per tick | 6319 | 93.3% | 1.0000 | False |
| verified · after cost, first entry per contract | 581 | 33.3% | 0.9998 | True |

Repeated tick observations can share one outcome. The bounded seven-day cohort cannot meet the established 14-day Phase A gate. Settlement returns evaluate holding through expiry. The primary verdict evaluates early liquidation.

## Reproduction and operations

On the Captain host use the TESTING.md prospective command with both --ticks arguments pointed to the mounted and staged copies inside ~/.local/share/northstar-forward-39/freeze-dec09. Use staged-labels.json for the initial result and public-finalized-labels.json for the later settlement diagnostic. Choose a fresh output directory each time. The two snapshots were each run twice, with byte-identical results.json within each pair. Full raw snapshots, hashes by filename, and label rows are retained locally.

- Frozen tick manifest SHA-256: `0a93a5cf0d9a7cffcf137bed6deba5dfa3eac75d5288dfb0c98578968f1d2251`
- Cohort config SHA-256: `e648e9590ee597775068d842864d5e0931cbc268b66348df425cc20a6f1fc5f4`
- Initial and later label snapshot SHA-256: `07e3ad89c5dd9fe5209b3ffb42e1d7bac6dff1c5e16e3197e53b07c1c6fbaaa1`, `7fa4d64f73f4a00d61f1c5705ee2ee0bed8e8eb66bcd6c9f719c51daad2ca792`
- Initial and later result SHA-256: `686b5b20087e9e27f616349bd66a930c93ed2eab5a832e7d26aa41e4020a1c7a`, `ed6eb7a6724afc661c83f00fb2c58c3fb72262857ef8a6f4a6dad998ebb6bacf`
- Both independent paper clocks reported day 23, last active December 9. Revert the research PR to roll back.

The 672 slots had 56, 73, 96, 96, 91, 96 and 96 observed windows in successive 24-hour periods beginning at 10:00 UTC. The longest gap covered 59 consecutive windows ending December 3 at 15:45 UTC, overlapping the documented overnight hibernation. The 28,963 readable mounted files and 243 staged files had no overlapping filenames. They supplied 28,047 in-window decision rows, including 28,046 verified usable observations. Among covered markets the median was 49 usable quotes, with a range of 1–53. One zero-byte mounted file was preserved as missing input. The retrospectively recovered Coinbase candles were excluded.

Validation: 120 tests passed, both repeat comparisons matched, and the final NorthStar specialist review reported zero verified findings. The seven-day UTC interval spans portions of eight calendar dates. Both host paper-clock files retained their pre-scoring hashes.
