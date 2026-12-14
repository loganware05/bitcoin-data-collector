# BTC / 15 PR 3 · Repricing and distance

Status **APPROVED** by the Captain on December 14, 2026, “Approve PR 3 and proceed”. Scope follows the approved dependency map and handoff §6. Base 42b9007 after PR 2.

1. Add a read-only offline Python consumer for v1 journals. At t and t−60s match backward by receipt and journal availability on one contract. Apply PR 1 verified BRTI and quote checks. Freeze source age ≤30s and absolute receipt skew ≤5s. Report both moves, gap in percentage points, actual durations, spreads, ages, lags and reasons. Keep probability independent of venue prices.
2. Compare normalized index distance at 55% annual volatility and trailing realized volatility. Freeze a 300s trailing window, at least four distinct earlier source times and no gaps over 45s. Use elapsed-time log-return variance. Flag final-minute estimates as instantaneous. No closing-average feature, trade direction or efficacy claim.
3. Validate examples, stale/invalid data, gaps, late receipts, rollover, irregular samples, truncated replay and unchanged decisions. Run compilation, pytest, security and NorthStar adversarial review. Document limitations and rollback, prepare PR. No trial, credential access, observer, strategy, UI or deployment changes. Roll back by reverting this independent consumer.
4. NorthStar budget for btc15-repricing-distance is 8 iterations, 2 failed cycles, 360 active minutes and $0 purchases. Track usage in .agent/budgets and stop with a report under .agent/evidence at a limit.
