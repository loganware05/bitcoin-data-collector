# BTC / 15 paper tracker review

Issue #49 · Base a11f307 · December 12, 2026

[Desktop](tracker.png) · [Phone](tracker-mobile.png) · [Test commands](../../../TESTING.md) · [Operator instructions](../../../terminal/README.md)

Both screenshots contain synthetic records from a disposable ledger. The browser test generated two settled trades, a missed entry, a pending position and an open partial fill. The example closed amounts were +$1.95 and −$3.05, for −$1.10 net after modeled costs. These numbers are test expectations only.

## Verification

- Clean npm install, TypeScript, Vite production build and npm audit passed. Both feed configurations passed 36 terminal tests. The 123 Python tests passed with an existing pytz deprecation warning. Node 22.17 issued its experimental SQLite warning.
- Both production browser profiles passed. Checked the full desktop table, compact mobile entries at 390px, focus and scrolling, numeric labels, status text, closed results and absence of the tracker in Replay. Offline mode created no ledger. This was a manual accessibility review with browser assertions.
- Loopback smoke testing confirmed the worker timestamp advanced between requests with the browser closed. The tracker was waiting for an eligible report with zero attempts. The monitor was available with execution denied, all four public feeds responded, and 186 candidate replay windows remained accessible. Both original KXBTC15M paper ledgers inspected remained empty.
- An in-memory comparison of a December 12 archive record and the corresponding public finalized market passed the ticker, strike, timestamp, binary result and payout checks. The comparison wrote no ledger entries. A full natural settlement still depends on a qualifying signal, observable depth and a finalized result.

## Adversarial review

The monitor and exchange remain read-only. The independent worker starts after loopback bind. Browser requests cannot initiate an entry, select a ledger or submit a market. The web process makes fixed-host public GET requests with ticker checks, bounded response size, timeouts and redirects disabled. Only the local worker writes private simulation state. Keep the data directory trusted and the server on loopback. Local processes can read the dashboard.

SQLite enforces unique tickers and closing times. Exposure checks and insertion share an immediate transaction. Repeat observations, stale signals, partial or crossed books, duplicate processes, future timestamps, failed requests, restart and conflicting final results were reviewed. Pending entries retain exposure until confirmed. The order book reports local receipt time. Displayed liquidity can change before any real order would be matched. No real orders exist.

## Rollback

Stop the server before backup. Preserve the private ledger directory, including SQLite side files. Restart with `BTC15_PAPER_TRACKER=0 npm --prefix terminal run collector` to pause tracking. To remove the feature, run the prior checkout at `rollback/pre-btc15-paper-tracker` or revert the PR after merge. The previous version ignores this ledger. No monitor restart, scheduled task change or execution-gate migration is needed.
