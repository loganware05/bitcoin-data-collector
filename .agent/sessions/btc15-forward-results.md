# BTC / 15 forward results

The Captain approved the monitor plan in chat on December 13. Issue #51, base a91cbda and checkpoint rollback/pre-btc15-forward-results. Scope is the local paper terminal. The experiment, trading gates and schedules remain independent.

The server reads published exports and reconciles them against individual records, including missed entries that share a market final. The UI isolates the tracker, experiment and replay. Initial type, unit, integration, build, audit, Python and browser checks passed. Review found the latest step at the right chart edge was hard to read.

A cold-load viewport check exposed an early jump to the still-loading results. Updated scroll timing and added a regression assertion. Subsequent fixture and live checks passed. The local terminal uses the existing paper ledger, and the observer stayed running throughout. Evidence and rollback are in docs/evidence/btc15-forward-results. The Captain retains merge control.
