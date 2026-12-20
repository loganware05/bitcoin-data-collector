# Offline timed depth validation · issue 78

Run from the repository root with Python 3.12 and the research dependencies. Use only a closed synthetic export. No active SQLite handle, API, scheduler, credentials, live capture or dashboard integration is involved.

```sh
python -m pytest tests/test_btc15_timed.py -q
python -m pytest tests/ -q
python kxbtc15m_timed.py synthetic.jsonl
```

## Input contract

UTF-8 JSON lines. First line is an object with schema btc15-timed-synthetic-v1 and start, a timezone-aware quarter-hour boundary. Subsequent lines are arrays [receipt, kind, payload] ordered by shared UTC receipt, with file order breaking ties. Preserve microseconds and original monitor cadence. No forward fill, deduplication across sources or sorting by exchange time. End exactly 48 hours later with one end event and empty object. No replacement windows. See the events helper and replay test in tests/test_btc15_timed.py for a complete example.

* Use the frozen P1 event payloads unchanged. Discover a single matching contract before its snapshot and index data. A disconnect or sequence failure invalidates depth. Snapshots start new continuity epochs. The frozen replay independently verifies pair, bilateral and coverage totals. Its pair receipt can follow an index and never selects a signal.
* Supply clock events at the start of each disjoint verified interval with an exclusive until timestamp clipped to contract close. Split intervals at clock failures and window boundaries. Supply a fresh snapshot within each interval. Silence or an offset alone cannot establish trust. The interval must include the momentum reference and extend beyond the delayed check. This is a retrospective validity mask, never a signal input.
* Supply one monitor event per original unambiguous monitor observation, including missing prices before any quote filtering. Preserve its original timestamp, contract_ticker, open_time_utc, close_time_utc, target_price, settlement_index, settlement_index_source, series, approval and evidence flags and nullable yes/no bids and asks. Use monitor_gap at the onset of missing or ambiguous coverage. Export completeness must be independently verified before any future use. Sparse rows alone cannot establish coverage.

## Interpretation

Use the latest same-contract observation 30–55 seconds earlier. Keep the first qualifying signal with 180–480 seconds left, within $20 excluding zero, with momentum in the direction of the distance. The comparator applies the original bid/ask filter before history and selection. It compares signals only. A missing chosen monitor ask is unsuccessful even with independent depth. Use the contemporaneous verified book ask as the executable limit. Evaluate one contract of cumulative displayed depth through that limit, including events exactly at the deadline. Even a successful result cannot establish a fill.

The JSON report includes source digest, total and two successive 24-hour summaries. Evaluable means at least one timed observation with history and no reported monitor gap. A signal observed after a gap stays in the denominator as incomplete. Signals with gaps overlap missing coverage. Initial means use valid initial books only. Each delay reports mutually exclusive outcomes, unknown subset, success fraction over all first signals and descriptive 95% Wilson interval. Zero signals yields null. Primary delay is 1000 ms. 250 and 2000 ms are sensitivities. Serial dependence can reduce effective sample size.

Synthetic thresholds of 183 covered windows and 95% bilateral among timely verified pairs are descriptive. The frozen pass field stays null. No inference about returns, approval, trial #65 or deployment follows. A later approved capture and registration must pin all inputs, clock evidence, sources, versions, hashes and UTC bounds before collecting unseen data.

## Evidence and rollback

Two replays of the same synthetic file produced identical reports and unchanged bytes. Direct fixture comparison with the frozen observer matched both sides with and without a missing ask. In both missing cases the original selected second 435 while the amended rule retained second 420. Tests cover receipt boundaries, no look-ahead, price and size loss, clock expiry, disconnects, invalid identity and end markers. Revert the scorer PR to roll back. Preserve evidence and leave existing jobs untouched.
