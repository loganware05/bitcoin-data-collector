# NorthStar budget · btc15-signal-integrity

Approved PR 1 only · #53 · 2026-12-14 05:52 UTC
Limits of 8 iterations, 2 failed validation cycles, 360 active minutes and zero purchases. Stop at any limit, scope change, destructive operation or unresolved high security risk. Record a Budget Stop Report in the plan evidence directory.

## Usage log

0. Approved, isolated base 6f26970d. No implementation iterations, failed cycles or incremental spend.
1. Reproduced four expected pre-fix failures with synthetic inputs. Test-first baseline, no failed implementation validation cycles. No purchases.
2. At 05:58 UTC, six active minutes, $0. First implementation validation found a clock mismatch between a frozen monitor and wall-time decision. Python 163 passed, 1 failed. Both terminal profiles 45 passed, lint and build passed, audit clean. One failed cycle in total.
3. 06:00 UTC, eight active minutes, $0. Monitor now supplies its own decision clock. Both monitor regression tests passed. Bundled Chromium failed to launch before browser assertions. Used the documented CHROMIUM_PATH fallback and both browser profiles passed. One failed engineering validation cycle cumulatively.
4. 06:01 UTC, nine active minutes, $0. Added an isolated Phase B attribution check and stricter time, target and source guards. Static compilation and 166 Python tests passed. NorthStar preliminary review had zero verified findings and flagged broad exception handling for inspection. One failed validation cycle cumulatively.
5. 06:03 UTC, eleven active minutes, $0. Final 167 Python tests and both 46-test terminal profiles passed. Both browser profiles passed again, build and audit passed. Verified all six NorthStar import warnings directly. Cumulative failed validation cycles 1.
6. 06:04 UTC. Reviewed the complete diff, private path and secret checks, links, rollback and screenshots. Only the negative test intentionally supplies an execution-enabled input. The validator rejects it. Final usage 6 of 8 iterations, 1 of 2 failed cycles, about 13 of 360 active minutes, $0 incremental purchases. Implementation complete.
