# BTC / 15 historical depth and paper results

Approved by the Captain in chat on December 12, 2026. Plan ID `btc15-depth-replay`. Base `cursor/kalshi-live-decision-system` at ac7d6d1. Use a dedicated issue, rollback tag and feature worktree.

1. Read completed local depth_v1 windows through the loopback collector. Validate timing, filename, ticker and matching monitor report. Bound reads, reject conflicts, keep one-sided samples and leave missing data blank. Preserve offline use.
2. Offer a Replay archive selector, clock-aware ladder and accessible YES/NO bid heatmap. Include current-session depth in Connected and support clock-limited exports and imports.
3. Add closed paper result history, cumulative P&L, drawdown, wins, losses, flat results and averages. Separate sources. Never infer results from quotes or reconstruct benchmark trades.
4. Validate normalization, malformed and future data, state separation, API restrictions, desktop and mobile interactions and screenshots. Run TypeScript, terminal tests, npm audit, production build, collector regression tests and local smoke checks. Review security, accessibility and rollback. Update docs and prepare a PR.

NorthStar capability planning covers the existing React, TypeScript and Node implementation, testing and review. The First Mate performs the work. Allow eight iterations, six active hours and no paid purchases. Track in `.agent/budgets/btc15-depth-replay.md` and stop at any limit with a report under `.agent/evidence/btc15-depth-replay/`.

Keep the collector schedule, data, trials, strategies and execution gates unchanged. No credentials, live orders or external deployment. Stop the local terminal and revert this PR or restart from rollback/pre-btc15-depth-replay to restore #46.

Planning correction. The prior milestone’s two-failure limit was copied into this draft after the Captain approved the scope. It was not part of that approval. Log each failed check and retain the iteration, time and cost limits.
