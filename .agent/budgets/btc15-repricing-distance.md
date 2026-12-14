# Autonomy Budget Ledger

## Metadata

- Plan ID: btc15-repricing-distance
- Issue: #57
- Branch: feature/57-btc15-repricing-distance
- Created: 2026-12-14 18:57 UTC
- Last updated: 2026-12-14
- Status: COMPLETE

## Limits (from approved plan)

- Maximum iterations: 8
- Maximum failed validation cycles: 2
- Maximum estimated cost (USD): No purchases
- Maximum elapsed minutes: 360
- Stop on scope change: true
- Stop on destructive operation: true
- Stop on unresolved security high: true

## Usage

- Iterations used: 2
- Failed validation cycles: 1
- Estimated cost used (USD): 0
- Cost is estimate: true
- Elapsed minutes: 4

## Cycle log

<!-- One line per cycle: date | iteration N | result | notes -->

2026-12-14 | planning | Approved scope, checkpoint, linked issue and frozen timing policy.

2026-12-14 | 1 | 21 passed, one failed. Rollover fixture tagged the new index with the old ticker.

2026-12-14 | 2 | Corrected paired fixture, tested wrong ticker separately. Compilation and full suite passed, 205 tests.

## Stop condition

When any usage field meets or exceeds its limit, stop immediately and write a
Budget Stop Report under `.agent/evidence/<slug>/BUDGET_STOP_REPORT.md`.
