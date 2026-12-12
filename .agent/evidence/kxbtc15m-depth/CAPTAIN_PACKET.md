# Captain packet · P1 depth shakeout · December 12

**Decision: P1 missed both registered acceptance thresholds.** Keep P2 pending. Coverage was 175/192 (91.15%) against 183 required. Of 8,066 timely verified book/index pairs, 7,544 had valid bilateral depth (93.53%, threshold 95%). All 522 paired failures were classified as one-sided books. Those samples cannot establish prices on both sides. A parseable bilateral book alone does not guarantee a five-contract fill.

## Why 17 windows were missing

| UTC interval, end exclusive | Windows | Evidence |
|---|---:|---|
| Dec 10 08:00–10:00 | 8 | All 353 companion samples recorded during this interval referenced the 07:45–08:00 contract, KXBTC15M-26DEC100300-00. The active-window filter correctly excluded these expired observations. The data does not establish why market discovery kept returning the expired ticker. |
| Dec 12 00:45–03:00 | 9 | Host power logs recorded clamshell sleep at Dec 12 00:23:45 UTC, intermittent maintenance wakes and full wake at 03:00:59 UTC. This was the longest consecutive run of missing windows. |

The median gap between accepted pairs was 17.824 seconds and p95 was 23.678 seconds. Median index-to-book receipt skew was 0.802 seconds and p95 was 3.053 seconds. The final verified index receipt was 06:14:46.094 UTC on Dec 12, followed by the book at 06:14:46.842 UTC. Unknown exchange book timestamps remain unknown; receipt skew measures local timing. No files were quarantined.

## Reproduction and rollback

The source inventory was 8,738 mounted and 6 staged companion files. Each frozen file passed its SHA-256 check. The manifest SHA-256 is e3bf1fe810089985dd626a39a112f5c4b39bf3380a8d8ead5ed389a94ab95866. From this worktree:

```bash
freeze="$HOME/.local/share/northstar-depth-41/close-dec12"
(cd "$freeze" && shasum -a 256 -c manifest.sha256 >/dev/null)
python3 kxbtc15m_depth_health.py --start 2026-12-10T06:15:00+00:00 "$freeze/mounted" "$freeze/staged"
```

Two independent scorer invocations returned byte-identical JSON with SHA-256 cfe1472997c16ac2aa3840f58ea48867ecc237f8d0979760f4e91939c295d072. The aggregate report lists each missing window individually. Raw companions, power-event evidence and the per-file manifest are retained on the Captain host.

At 06:30:39 UTC the trial agent was replaced by the original saved plist and bootstrapped. The installed plist matched its backup byte-for-byte. Fresh baseline ticks at 06:30:40 and 06:31:03 UTC each had one decision and CF Benchmarks provenance, with no corresponding depth companion. Both paper clocks reported day 26, active December 12. The full suite passed 123 tests with one dependency deprecation warning.

Before repeating a trial, investigate the expired-market discovery sequence and resolve how the collector can remain awake for the observation period. Track one-sided liquidity separately from missing quotes. Any new trial or deployment needs a separate Captain decision.

The final NorthStar review repeated seven import-boundary flags involving four distinct names. Direct runtime imports and the full suite succeeded; these matched the previously triaged static-index false positives. No new verified runtime defect was identified by that review.
