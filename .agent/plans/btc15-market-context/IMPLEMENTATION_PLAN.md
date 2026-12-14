# BTC / 15 PR 4 · Market context

**APPROVED** by the Captain on December 14, 2026, “Approve PR 4 and proceed”. Base 944158c after #58. Scope follows handoff §6 and the approved dependency map.

1. Extend offline observation output with independently switchable closing average, taker flow, liquidity and contract-open Coinbase BTC-USD VWAP. Keep the PR 3 CLI default stable. No active trading, trial, observer, panel or capture changes.
2. Require verified contract-specific equal weights, official target, comparator, rounding, explicit grid, original BRTI samples and complete elapsed coverage before computing remaining average. At completion await settlement. Report fraction and index gap. Never infer missing samples.
3. Require complete executed-volume coverage, deduplicate prints, sign initiating outcomes and separate flow from depth. Track prior print sizes, replenishment, spread, sizes and five-contract asks. Reset Coinbase at open and track slope, crossings, gaps, maker direction and target distance. Support timestamped offline supplemental records for data absent from v1. Missing or unsupported data stays null.
4. Test synthetic examples, receipt cutoffs, missing coverage, recovery, rollover and independent switches. Run static checks, pytest, security and NorthStar review. Document limitations, sources, tests and rollback. Prepare a PR. Roll back by disabling the optional reader or reverting this PR. No empirical forecast claim.
5. NorthStar btc15-market-context budget is 8 iterations, 2 failed validation cycles, 360 active minutes and zero purchases. Track in .agent/budgets, stop at any limit with a report in .agent/evidence.
