# BTC15 label integrity · #68

## Scope

The shadow report compares evidence offline. It never updates validation_status.json, starts a job, fetches a page, submits an order or changes a gate. Existing production jobs still need a separately approved rollout. Legacy counts may include repeated ticks or outcomes without a decision. Only the proposed comparison counts one verified, matched contract once. A successful comparison is not a Phase A result.

## Reproduction

Use an isolated directory per study, a fixed UTC interval, synthetic fixtures and a private local filesystem. Run from the repository root.

```sh
python -m pytest -q tests/test_btc15_tick_reader.py tests/test_btc15_label_history.py tests/test_kxbtc15m_verified_index_labels.py tests/test_btc15_validation.py
python -m pytest -q tests/
bash -n scripts/verdant/kxbtc15m_labels.sh
bash -n scripts/verdant/kxbtc15m_monitor.sh
```

The command below uses prepared offline inputs. Both directories are required even if one is missing. A missing root must remain missing. Pass the immutable producer revision for captured inputs or fixture for synthetic data. The state directory must be owner-only, separate from both roots and dedicated to this tool.

```sh
python kxbtc15m_label_shadow.py --local "$LOCAL_COPY" --external "$EXTERNAL_COPY" \
  --state "$PRIVATE_SHADOW" --pages "$CAPTURED_PAGES" --producer fixture \
  --start 2026-11-14T00:00:00Z --cutoff 2026-11-28T00:00:00Z
```

Captured pages are JSON keyed by first and subsequent opaque cursor values. Each contains markets, next (null at exhaustion), and received (actual receipt in UTC). Each market must supply series_ticker, ticker, status finalized, close_time, finalized_at, floor_strike, expiration_value and result yes or no. Missing or ambiguous fields cannot be inferred. The offline contract requires normalized evidence. Confirm the provider field mapping separately before any rollout. Never substitute fetch time for finalization. The five-page cap reports incomplete history when a next cursor remains. Older facts persist. First recorded receipts govern cutoff eligibility. Use chronological generations. For older exports lacking this evidence use stage_legacy only. Those rows never qualify.

## Interpretation and audit

Use read_report with the current UTC time. The CLI applies the same freshness check, so historical examples show stale. For deterministic study comparisons use read_report with the registered cutoff on isolated copies. Compare roots and combined metrics, excluding generation and cache metadata. A verified day uses UTC decision time. A contract requires pre-close evidence and a final outcome received strictly before cutoff. Reported ranges are complete quarter hours without parsed tick envelopes. An envelope alone cannot establish a verified decision. Inspect pending contracts, rejected files, collisions, mixed revisions and one-sided source coverage before interpreting totals.

The writer locks one private state directory, records generations in shadow-v1.sqlite and publishes generation files through current.json. The refreshing marker invalidates prior readiness on interruption. A degraded generation retains the last complete cutoff and earlier artifacts. Treat the private database as sensitive. Inspect inventory by generation and reason for logical quarantine. No input is deleted. An unchanged metadata fingerprint saves file reads. For an independent audit rebuild from immutable input copies into a fresh state directory. Metadata caching is not a substitute for cryptographic verification.

## Operator handoff and rollback

1. After separate authorization, preserve hashes, copy both input roots at one cutoff, identify actual launchd checkout revisions and effective overrides. Both Verdant wrappers select the external directory when available and otherwise use local staging. Confirm mounted volume identity before collecting. Never drop an expected root because a mount is absent.
2. Compare source counts, unresolved ranges and rejection digests to the baseline. Preserve damaged files. Compare two independent replays with the same cutoff and reconcile all differences. Confirm a newly emitted monitor envelope includes a verified observation ID and quote. Trace it through authoritative finalization. If unavailable, report insufficient evidence.
3. Keep the active seven-day experiment isolated. Require separate approval for live adapters, deployment or gate migration. No cutover under this plan.
4. Revert stages 3, 2, 1 in reverse order before activation. For a future approved rollout, stop only the new writer, preserve its state, restore the pinned prior configuration and report pointer, and check hashes. Rehearse on a private copy. Verify an interrupted, stale or mixed report remains blocked. Never copy a prior positive flag into current evidence.

## Offline evidence

The full suite passed 252 tests. Coverage includes monitor fixtures, the 564/33 and 43/18 tick/contract examples, 13/50, 14/49 and 14/50 boundaries, zero eligible legacy rows, changed inputs, page failure, duplicate sources, corrections, mount loss, rollback and mixed report rejection. NorthStar's Python module-alias findings were checked against imports exercised by pytest.

A local synthetic benchmark with 140,000 identical empty envelopes across two roots took 16.18 seconds cold and 2.33 seconds on repeat, reusing 140,000 file fingerprints. It remained blocked. This measures directory ingestion and cache cost only. It does not establish full-scale verified quote evaluation time, external drive performance or actual readiness.
