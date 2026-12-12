# BTC / 15 automated paper tracking

Captain approved the automation and settlement milestone in chat on December 12, 2026. Plan ID `btc15-paper-tracker`. Base a11f307 on `cursor/kalshi-live-decision-system`. Create a dedicated issue, branch, rollback checkpoint and worktree.

1. Track forward only while the local collector server runs. Use existing KXBTC15M v1 candidate thresholds and the terminal’s paper eligibility checks. Simulate up to five contracts once per window against a fresh opposing bid, bounded by displayed size and decision ask. Record explicit no-fill, partial, open and closed states. Use reported fees and v1 slippage. Never treat a call or mark as realized P&L.
2. Keep a private SQLite ledger outside the repo. Enforce uniqueness, atomic updates, restart recovery and exposure limits. Recheck pending positions against final public Kalshi outcomes after close with bounded GET requests, identity and time checks, and retries. No credentials, trading endpoints, backfills, clock changes or scheduled jobs. Preserve offline mode, custom data isolation and the original daily strategy.
3. Show tracker status, positions, costs, settlement and net history in Connected Paper results. Isolate Demo, Replay and the historical benchmark. Keep GET requests read-only. Document data, limitations and rollback.
4. Test both sides, partial and missing liquidity, duplicate and stale ticks, conflicts, restart, finality, pricing, delayed settlements and outages. Run type checks, unit and integration suites, production build, audit, desktop and mobile browser validation, screenshots and loopback smoke checks. Review security, accessibility and rollback. Prepare a PR.

NorthStar planning covers implementation, testing, review and evidence. The First Mate performs the work. Track 8 iterations, 360 active minutes and no paid purchases in `.agent/budgets/btc15-paper-tracker.md`. Record validation failures. Stop at any limit and write a report under `.agent/evidence/btc15-paper-tracker/`.

Disable tracking with BTC15_PAPER_TRACKER=0 or restore rollback/pre-btc15-paper-tracker. Stop the server before switching versions. Preserve the separate ledger. No migration of monitor or execution-gate state.
