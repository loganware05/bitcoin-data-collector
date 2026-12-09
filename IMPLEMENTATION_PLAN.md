# Prospective KXBTC15M paper replication

**APPROVED by Captain in chat** · December 2, 2026. The merged source baseline is 0a4dfcad3290f74a7612e01cf71b5b6ec69a2f89. PR #38 fixed both five-contract rules. The Captain's objective is a $1 net early exit per scheduled market.

## Protocol

1. Use the first UTC quarter-hour starting at or after explicit approval of this plan. Include every scheduled market opening in the following seven consecutive 24-hour periods (672 windows). Publish the start, end and rule hashes before examining outcomes. Retain interruptions within the denominator. Use existing collector data and isolated research outputs.
2. Reuse both existing entry and exit rules, the recorded two-cent fee per contract per side, and the existing latency, slippage and size scenarios. Record hashes of the replay code, cohort configuration, raw ticks and label snapshot. Report capture gaps, stale quotes, index sources and quote depth. Executions inferred from top-of-book are hypothetical.
3. Primary endpoint per rule is the fraction of the 672 scheduled windows yielding a sampled early exit of at least $1 net. Report known failures, missing markets, missing exits, upper and lower hit bounds, realized P&L, unresolved exposure, worst window and drawdown. A known miss refutes the every-market objective. Stratify near-even pricing by signed target distance and time remaining, and evaluate velocity with coefficients trained solely on the historical training period. Score cross-market pairs using only earlier observations. Preserve an inconclusive outcome for inadequate coverage.
4. Repeat the two settlement diagnostics separately when final labels exist, counting unique contracts. Report label coverage and calendar days. Seven days cannot independently meet the established 14-day Phase A floor. Any extension uses a separately declared interval. Continue normal paper collection.
5. After approval, create the sprint issue, branch, rollback tag and isolated worktree. Build the cohort scorer and test interval boundaries, missing windows, delayed labels, unchanged replay results and absence of future-data leakage. Run the full pytest suite and NorthStar specialist review against the diff. Deliver reproducible commands, an input manifest, Captain packet, progress update and PR. Roll back by reverting the research PR. This plan authorizes paper analysis only.

## Budget and quality

Proposed ceiling of six active engineering hours, eight iterations, two failed validation cycles and zero incremental paid data/API purchases. Seven days of passive observation are separate from active engineering time. Track the ledger under .agent/budgets/ and file a Budget Stop Report when a limit is reached. Use NorthStar's Python evaluation, reproducibility, testing, evidence capture and issue/PR capabilities. All operational jobs and both existing paper clocks continue independently. Readiness requires separate Captain review.

Closeout on December 9: the approved cohort is complete. Both rules missed the early-exit objective. See .agent/evidence/kxbtc15m-forward/CAPTAIN_PACKET.md.
