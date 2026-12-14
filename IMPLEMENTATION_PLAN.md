# BTC / 15 · Capture and replay

- Status: **APPROVED**
- Captain approval December 14, 2026, “Approve PR 2 and proceed. Keep NorthStar in the loop.”
- Scope is PR 2 of the BTC / 15 handoff §5 and approved dependency map. Base 0400039 after #54. The trial requires separate authorization.

## Acceptance criteria

1. Add an independent, opt-in Python research recorder with versioned private storage. Reuse discovery, signed BRTI and five-contract calculations. Check authoritative windows, reject expired or ambiguous responses and bound retries. Never change the running monitor, observer, clocks, ledger, rules or execution locks.
2. Capture only public market channels via authenticated read-only transport. Record source and receipt times, identity, lag, coverage interruptions and reconnects. Replace books from snapshots and invalidate on sequence gaps. Deduplicate venue and trade ID. Keep missing coverage unknown.
3. Test offline with synthetic feeds, rollover, sleep, DST, restart, recovery and truncated replay. Report P1 coverage over 192 scheduled windows with 183 required and 95% bilateral depth among timely pairs. Separate outages from one-sided markets. No depth verdict before a separately approved complete trial.
4. Run compilation, focused and full pytest, security and NorthStar adversarial review. Include sanitized evidence, documentation and PR. Roll back by disabling this standalone command and reverting the PR to the checkpoint. Preserve archives. No UI, deployment, paid services, new trial, orders or strategy changes.

## NorthStar

Registry and capability planner ran locally. No capability gaps. First Mate owns discovery, Python implementation, tests, security review and delivery. Retain generated proposals in the control workspace. Limit 8 iterations, 2 failed cycles, 360 active minutes, no purchases. Track in .agent/budgets/btc15-capture-replay.md and stop at a limit with a Budget Stop Report under .agent/evidence/btc15-capture-replay/.
