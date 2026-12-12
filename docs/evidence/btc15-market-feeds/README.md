# BTC / 15 market feeds · #45

December 12, 2026 · Base `45d0cf33fe35098996f81b5ff880a9c379e1cdec`

[Desktop fixture](connected.png) · [Phone fixture](mobile.png) · [Test commands](../../../TESTING.md#btc--15-paper-terminal)

## Verification

Clean npm install, audit, TypeScript and Vite production build passed. npm found zero known vulnerabilities. The 24 Node tests passed in both configurations. The Python suite passed 123 tests with an existing pytz deprecation warning.

Chromium exercised the production server with a Python-generated paper fixture. Both the offline and simulated-provider walkthroughs passed. The latter checked the venue switch, settlement chart switch, both bid tables, a new tick, keyboard dialog dismissal, export, Replay isolation and an interrupted market connection. Desktop and phone screenshots use synthetic data. Visual review covered the contrast of the bars and price text, visible side labels, keyboard controls, horizontally scrollable tables and narrow-screen layout. No screen-reader certification was performed.

The local production smoke test returned 90 completed Coinbase candles, 100 recent trades from each venue and 10 levels on each side of the active Kalshi contract. This verifies a sample only. It makes no claim about coverage, exchange latency or fill quality.

## Review

The new route shares the existing loopback, request method, origin, query and rate checks. It derives the contract from the monitor, permits fixed public HTTPS reads, rejects redirects and bounds response time and size. Tests cover provider errors, malformed data, fractional sizes, taker side, expired markets, future timestamps, completed candle timing and unreliable books. The terminal keeps public data in memory. No Python collection, launch agent, paper state or trading changes were made.

## Rollback

Stop the server and restart with `BTC15_OFFLINE=1 npm --prefix terminal run collector` to disable provider requests. For full rollback, revert the feature PR on a new branch and check against the local tag `rollback/pre-btc15-market-feeds`. Restart the previous terminal. No migration or monitor restart is required.
