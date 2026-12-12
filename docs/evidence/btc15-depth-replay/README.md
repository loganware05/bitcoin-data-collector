# BTC / 15 depth replay review

Issue #47 · Base ac7d6d1 · December 12, 2026

## Browser evidence

[Replay on desktop](replay.png) · [Replay on phone](replay-mobile.png) · [Synthetic paper outcomes](paper.png) · [Connected fixture](connected.png) · [Phone fixture](mobile.png)

The production browser test generates 56 paired observations in a 60-interval window. Four missing columns remain black. Keyboard inspection changes the price band. Rewinding clears the ladder, heatmap values and closed results. The tests also switch between local files, Demo and Connected. The paper example contains synthetic outcomes. The current monitor has no result ledger attached.

## Review

- The collector serves loopback GET requests with host and origin restrictions, a rate limit and no query parameters. Only listed window identifiers can select archive data. The browser cannot submit a path, endpoint, or ticker. Each input must be a regular file up to 128 KiB. Final symlinks and linked depth directories are rejected. Use trusted collector roots.
- The archive matches version, filename, ticker, paper flags and contract times. A receipt must fall within 30 seconds after its decision and before the window closes. File start times select the candidate quarter. A capture straddling a quarter boundary can be omitted. The loader reads four pairs at a time, rejects conflicting copies and limits output to 5 MiB. No writes, trading credentials, strategies or schedules were added.
- The map aggregates size by price within a single sample per interval. A numeric readout, keyboard sliders, bid tables, and a detailed paper history accompany color and chart encodings. The 390px browser run checks horizontal overflow. The review covers keyboard use and visual inspection, with no formal accessibility certification.
- Duplicate, invalid or mismatched paper outcomes do not count as trades. Closed P&L comes from supplied net amounts. Missing evidence contributes no invented zero return. The chart uses close order, with flat trades included in the win-rate denominator.

## Rollback

Stop the local terminal process. Run the previous checkout at ac7d6d1 (local tag `rollback/pre-btc15-depth-replay`) with `npm --prefix terminal run collector`. After merge, revert the PR to remove the feature. No data migration or monitor restart is required. Previous window exports still work. Older terminal versions ignore the optional book field.

## Validation on December 12, 2026

Clean install, TypeScript, production build and npm audit passed. All 29 Node tests passed with public feeds enabled and disabled. All 123 Python tests passed with one existing pytz deprecation warning. Both production browser profiles passed. See [testing commands](../../../TESTING.md).

The loopback smoke test listed 186 candidate quarters. The 06:15 UTC window returned 47 reports and 47 matching books. The live endpoint returned a current paper report, completed candles, Kalshi and Coinbase trades and bid depth. The source ledger was empty. No live performance was inferred.
