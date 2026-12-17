
## Research clock #73
Offline stage A adds a bounded round and private audit for future operators. No change to existing jobs. Revert in reverse stage order.
Run python -m pytest tests/test_btc15_clock.py -q using injected child processes. Stage A passed 249 tests including a three-stall round in under 4.5 seconds. No network requested.

## Future operator wiring

For a separately approved run, pin the operator, clock, recovery, capture, journal and client dependencies in the registration. Never reuse a previous trial directory. Create a private run directory (0700), journal and run-specific status.json and clock.jsonl there. Validate ownership, the registration, start time and an independent fixed deadline before opening the writer. Instantiate Sampler with the audit path and Recorder with that journal, sampler, status path and a mandatory guard callable. Call Recorder.run with a bounded, clock-aware research client and the capture socket context factory. Use the same trusted clock for index receipt checks. Keep the raw wall clock and monotonic providers independent of corrected time. Limit blocking network calls and enforce the outer deadline even during sleep or a hanging provider. A control-plane or storage failure must stop the operator. Do not put it in a second automatic retry loop.

The guard must return false immediately on STOP, invalid pins, registration expiry or the disk reserve floor. The operator alone retries time consensus. Discontinuities over 150 ms between elapsed clocks or an unobserved interval over 30 seconds require revalidation. End without a trusted closing marker remains incomplete. Never synthesize one. Restart only under the original still-valid registration with the same journal and last-failure status. Run the existing scorer twice on the stopped archive. This implementation is opt-in and has no service installation or launch path.

Simulated outages of 1,748 and 2,846 seconds exercise trust expiry, recovery and replay. The socket fixture verifies unwind and fresh subscription. Run python -m pytest -q tests/test_btc15_recovery.py. Rollback before a future deployment by reverting dependent stages in reverse order. After deployment restore the prior pinned operator only between trials and retain all evidence.
