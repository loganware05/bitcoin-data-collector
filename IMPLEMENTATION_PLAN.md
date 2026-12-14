# BTC / 15 · Trustworthy quotes and index observations

- Status: **APPROVED**
- Plan ID `btc15-signal-integrity`
- [Issue #53](https://github.com/loganware05/bitcoin-data-collector/issues/53) · `fix/53-btc15-signal-integrity` · `rollback/pre-btc15-signal-integrity` at `6f26970d`
- Prepared on December 13, 2026 by NorthStar’s First Mate for Logan Ware, Captain
- **PR 1 approved** for offline implementation, review and PR preparation. No deployment, observation trial, strategy change or live execution.

## Delivery

**PR 1 implementation and offline validation complete.** See [the evidence, limitations and rollback](.agent/evidence/btc15-signal-integrity/README.md). Hold activation until the feed can demonstrate quote-specific timestamps. The discovery record and proposed later milestones below are retained for review.

## Decision in brief

The Python engine can turn a missing ask into a false paper signal. It can also accept the contract’s own target as independent BTC evidence. Both behaviors reproduced at the reviewed revision. A change to the provider alone would leave two consumers able to count rejected observations. Fix the inputs and their evidence checks together before measuring forecast quality.

The research question stays open. Five minutes before close, does the previous minute of Kalshi repricing improve the forecast of final YES after accounting for both the current YES midpoint and the independent BTC probability? The two controlled cases establish defects. They give no estimate of historical frequency, simulated fills, loss attribution or predictive value.

### Baseline and authority

| Check | Finding |
|---|---|
| Working checkout | `feature/19-agensi-promo-hygiene` at `f4c9fa4a377af98807b7d4dcfb912b7c48024c54`, 46 commits behind the default. Existing edits include the root plan, progress and paper state. Prior proposals and evidence are preserved. |
| Verified remote | [cursor/kalshi-live-decision-system at 6f26970d](https://github.com/loganware05/bitcoin-data-collector/commit/6f26970d280c548bef693041224f5b13ba643a92), exactly the review SHA. No intervening changes. Only the root `AGENTS.md` applies. |
| Offline execution | Existing clean checkout at `d72076213a92a6c3eefd477287f2adf4f0375b64` has the identical Git tree `96d8720edd7d38a2933aa9066ce1df4caca97271`. No branch switch, new checkout or edits there. Paths below refer to this tree. |
| Active issue | [#31](https://github.com/loganware05/bitcoin-data-collector/issues/31) is open for BRTI passthrough and settlement labels. No open issue covers this proposal. The current local branch refers to unrelated #19. #27 and #41 are closed. [#51](https://github.com/loganware05/bitcoin-data-collector/issues/51) closed with [PR #52](https://github.com/loganware05/bitcoin-data-collector/pull/52). Its approval covered the Forward experiment display only. |
| Inputs | Captain’s BTC / 15 T3 Code handoff, especially §4, and the four-page Signal Research Plan. Approval applies only to PR 1. The per-plan path protects the existing root plan. |

## Offline findings

### A · The missing side changes the price

I ran the handoff’s §4 Python diagnostic with network operations blocked and the fixture evidence override unset. The first market in `tests/fixtures/kxbtc15m/market_pack.json` has YES 48¢/54¢ and NO 46¢/52¢. Its update time fixes the clock at **2026-11-14 15:20 UTC**, ten minutes before close. The 39% YES override isolates arithmetic. The five-minute research cutoff is a separate test.

| Removed field | YES ask | NO ask | YES edge | NO edge | Reported spread | Python recommendation |
|---|---:|---:|---:|---:|---:|---|
| None | 54¢ | 52¢ | −17¢ | 7¢ | 6¢ | NO TRADE |
| `no_ask_dollars` | 54¢ | 46¢ | −17¢ | 13¢ | 6¢ | **BUY NO** |
| `yes_ask_dollars` | 48¢ | 52¢ | −11¢ | 7¢ | missing | NO TRADE |
| Both asks, additional check | missing | missing | missing | missing | missing | NO TRADE |

Every report kept `approved_for_execution=false` and fixture evidence false. The printed floating value `0.45999999999999996` represents 46¢. There was no substantive difference from the handoff. At 61% NO and a 2¢ modeled fee, a 6¢ price error moves the edge across the 10¢ engine threshold. The mirror case also loses the spread and drops liquidity from 0.6295 to 0.4495 because both were computed from the original YES book.

`kxbtc15m_decision_engine.py:82–109` complements the other **ask**. [Kalshi’s order book specification](https://docs.kalshi.com/getting_started/orderbook_responses) and the existing `kxbtc15m_depth.py:normalize` use the opposite **bid**. A synthetic bilateral ladder with the same bids and five contracts per side produced the correct 54¢/52¢ asks. At 35% YES, synthetic locked and crossed inputs both returned BUY NO with a zero spread. The engine clamps negative spreads and relies on words in reason messages to block recommendations. The depth helper rejects a cross but accepted an exact lock.

The terminal already prices from opposing bids in `terminal/server/paperModel.ts:39–56`. It checks freshness, size, the signal price and a separate strategy with 20¢ minimum edge and 5¢ maximum spread. This example fails those filters. No fill was demonstrated.

### B · A strike passes the source check

`from_kalshi_market_raw({"strike_price": 65586.65})` returned `SettlementIndexQuote(value=65586.65, source='kalshi_api', detail='market.strike_price')`. Calling `counts_as_edge_evidence(quote.source)` returned **True**. The same number can set both sides of the index-minus-target calculation.

- `kxbtc15m_index_provider.py:78–119` also accepted numeric `functional_strike`, `custom_strike` and a positive `settlement_value` of 1. The control cases `floor_strike`, `cap_strike`, `yes_strike` and `expiration_value` already returned unavailable. Preserve those exclusions.
- A mocked file key `cf_benchmarks_index` acquired a verified source. The monitor wrapper accepted an operator value relabeled `kalshi_api`. A mocked CF response for a different instrument dated 2020 still returned `cf_benchmarks`. No real file, credential or feed was used.
- `kalshi_client.py:232–277,409–439` accepts generic numeric fields and the final array element, sometimes retaining time separately. `kxbtc15m_monitor.py:113–165` reduces the result to value and source, rewrites the decision flag, then takes the first source for the envelope. The optional book is fetched **after** publication.
- In-memory regression assertions passed the complete control and failed both single omissions, strike exclusion and explicit-false exclusion. A mocked row with source `cf_benchmarks` and a false flag still counted as **one verified day** in `kxbtc15m_validation_status.summarize`.

### Existing coverage and historical cross-checks

The focused baseline passed **29 Python tests and 5 terminal tests**. The initial default Python lacked pytest, and a second interpreter skipped two signing tests. The installed Python 3.12.5 environment with the project dependencies ran all 29 without skips. Node 22.17.0 ran the five focused tests offline. No installation, full suite, browser run or service start was needed for discovery.

```sh
PYTEST_DISABLE_PLUGIN_AUTOLOAD=1 python3 -B -m pytest -p no:cacheprovider -q -rs \
  tests/test_kxbtc15m_decision_engine.py tests/test_kxbtc15m_depth.py \
  tests/test_kxbtc15m_real_market_validation.py tests/test_kxbtc15m_verified_index_labels.py \
  tests/test_kxbtc15m_live_readiness.py::test_counts_as_edge_evidence_by_source
(cd terminal && BTC15_OFFLINE=1 BTC15_PAPER_TRACKER=0 node --import tsx --test --test-name-pattern='^(admit only|YES, NO|ambiguous, mismatched|distinguishes missing|uses the Kalshi)' server/market.test.ts server/paper.test.ts)
```

I checked the committed evidence under `.agent/evidence/`. The following figures describe the original studies under their original definitions.

- **Distance and velocity.** All 828 distinct first signals in `kxbtc15m-distance-velocity/verified_returns.csv` reproduce the timing counts of 662 with over eight minutes left, 147 with three to eight minutes and 19 with under three minutes. Reading the encoded slot in America/New_York matched the next UTC quarter for all 828. The parser’s UTC-only ticker fallback missed all 828 when tested in isolation. This does not establish that the fallback ran in the study or caused expired discovery. Require authoritative window times for new evidence.
- **Forward study.** `kxbtc15m-forward/results-summary.json` and its Captain packet confirm 604/672 usable windows, 68 missing, 604 later matches, and both negative early-exit results. Velocity improved next-quote error overall and worsened it in the final minute. Within $20 of target, the 52.5%, 20.1% and 3.2% figures measure near-even quotes with over five minutes left, one to five minutes left and in the final minute respectively. The 581 first entries passed their diagnostic and 6,319 repeated ticks failed theirs. Seven days cannot clear the 14-day floor.
- **Depth.** `kxbtc15m-depth/final-health.json` and its packet confirm 175/192 windows and 7,544/8,066 bilateral pairs. All 522 failed pairs were one-sided. Eight missing windows referenced expired contracts and nine overlapped sleep. The cause of repeated expired discovery remains unknown. Keep P2 pending.
- **Separate observer.** The terminal reader validates three overlapping arms, five contracts and a 10¢ total entry fee. No private observer results were accessed. The display samples up to 100 prints per venue per request and retains 200. It cannot establish complete 60-second trade coverage.

## PR 1 · Proposed implementation and affected consumers

### 1. Normalize a single decision snapshot

- Add `kxbtc15m_quotes.py` for the 15-minute path. Read explicit units from the raw fields retained by `kalshi_client.normalize_market`. Reject non-finite, contradictory, out-of-range or malformed values before generic clamping. Use decimal or fixed-point prices through comparisons and preserve fractional size. Never use last price, volume or open interest as evidence of displayed size. Leave shared hourly normalization unchanged.
- Require the same ticker, KXBTC15M series, snapshot, positive size on both sides, and authoritative UTC open ≤ observation ≤ receipt ≤ decision < close for a 15-minute window. In `kxbtc15m_event_parser.py` distinguish explicit times from inferred ones. The ticker fallback and expected expiration cannot certify an opening time. Reject mismatched or ambiguous identity. Keep retry and rollover changes in PR 2.
- For missing asks only, derive YES from 1 − best NO bid and NO from 1 − best YES bid. Both may be reconstructed if both bids and all required evidence qualify. A conflicting observed ask blocks the snapshot. Record observed, derived or unavailable per side, the basis bid and size, snapshot identity, times and reason codes. Reuse the existing depth conversion where applicable and require a strictly positive spread on the new path. Preserve the P1 scorer and archive semantics.
- In `kxbtc15m_decision_engine.py`, recompute spread, liquidity and side edges from that same validated snapshot. Keep fee, confidence, edge, liquidity and time thresholds unchanged. Use explicit validity checks independent of reason text. Invalid inputs return NO TRADE, null actionable edges and stable reasons. Never use a later depth sidecar to repair an earlier decision.

### 2. Preserve independent index evidence

- In `kalshi_client.py` bind each returned value to its instrument, field, source timestamp, receipt and request provenance in one observation. Check the existing signed [BRTI passthrough](https://docs.kalshi.com/cfbenchmarks/rest-passthrough) response without logging request headers. Reject ambiguous, wrong-instrument, historical, future, stale or conflicting records. Select by valid observation time. Keep an instantaneous value distinct from a window average.
- In `kxbtc15m_index_provider.py`, extend `SettlementIndexQuote` and centralize verification. Exclude strike variants, payouts, labels, post-close revisions and final values. Numeric equality with a separately sourced target is allowed. Operator, proxy, file, fixture and override inputs retain their actual origin and cannot create verified evidence. Preserve the isolated fixture calculation path for deterministic tests. Require a trusted observation for the production confidence bonus.
- In `kxbtc15m_monitor.py`, keep market and index receipts separate through the decision. Reject untrusted source overrides. Record a version, ticker, observation ID, source and receipt timestamps, price origins, size, eligibility and reasons. Keep raw observations private and exclude raw payloads from browser projections. Emit versioned validation metadata on each report, keep the paper lock on report and envelope, and never promote one row from another. Use a conservative summary for mixed or empty ticks. Deduplicate exact repeats by observation identity for evidence counting and reject conflicting copies. Keep the existing atomic publication, polling and optional post-decision depth capture untouched.

### 3. Prevent downstream reclassification

| Consumer | PR 1 boundary |
|---|---|
| `scripts/execution-gate/kxbtc15m_validation_status.py` and `phase_b_kxbtc15m_paper_tick.py` in the same directory | Replace both ways of qualifying by source name alone. Use one check for day counts, candidates and fill attribution that requires the supported version, an explicit true flag and valid underlying quote and index evidence. Explicit false always wins. Keep legacy rows readable and report insufficient provenance separately. A missing spread cannot qualify as zero for new evidence. Preserve both clock implementations, risk logic, simulation, thresholds and state paths. |
| `kxbtc15m_settlement_labels.py`, `kxbtc15m_live_labels.py`, `kxbtc15m_ml.py`, `kxbtc15m_settlement_model.py` | Test the boundary between features and outcomes. Fixture-only exports must never count toward verified days. Preserve label harvesting, the existing lognormal model and its 55% default. The model lacks a realized closing-window accumulator. Leave training and scoring changes for later. |
| `kxbtc15m_depth.py`, `kxbtc15m_depth_health.py`, `scripts/research/kxbtc15m_{study,replay,forward}.py` | Compatibility checks only. The P1 health code tolerates unknown source age and the frozen scorers use old flags. Preserve their reports, source hashes and reproduction semantics. Do not use their output as proof of the new standard. |
| `terminal/src/domain/{evidence,decision}.ts`, `terminal/server/{collector,market,paperModel,paperTracker,archive}.ts` | Verify report compatibility and suppression using shared synthetic fixtures. Preserve the source-plus-flag gate, existing opposing-bid fill calculation, SQLite tracker and replay clock. No terminal runtime rewrite. Verify the browser fixture still exercises the intended states. |
| `terminal/server/experiment.ts`, `terminal/src/App.tsx`, `ForwardExperiment.tsx` and `LowerEvidencePanel.tsx` | No changes to the observer, its exports, results view or UI. No new capture, schedule, network calls, feed subscription or deployment. |

## Regression tests and acceptance criteria

Write the regression tests first in the approved worktree. Save baseline failures, positive controls and passing results. The following are proposed tests, separate from the discovery checks above.

| Test location | Required assertions |
|---|---|
| `tests/test_kxbtc15m_decision_engine.py` · missing sides and symmetry | Keep the exact §4 fixture as a negative evidence control. With fresh timestamped, sized synthetic inputs, complete, missing NO, missing YES and both omitted must agree at 54¢/52¢, 6¢ spread, −17¢/+7¢ modeled edges and NO TRADE at 39%. Mirror with a YES-favoring override. Check both origins, reconstructed liquidity and existing strong-YES behavior. With incomplete proof abstain. |
| New `tests/fixtures/kxbtc15m/quote_integrity.json`, `tests/test_kxbtc15m_quote_integrity.py` and `terminal/server/market.test.ts`, `terminal/server/paper.test.ts` | Share ladders and expected prices across Python and TypeScript. Include unsorted bids, sub-cent precision, cents versus dollars, fractional/zero size, empty or one-sided books, duplicates, invalid numbers, conflicting complements, crossed and locked books. Test immediately below, at and above thresholds. Compare pricing on eligible examples and independently assert each strategy’s decision. |
| `tests/test_kxbtc15m_verified_index_labels.py` and `tests/test_kxbtc15m_real_market_validation.py` | Parameterize all strike and settlement aliases. Reject source-only strings, file and CLI impersonation, missing times, stale or future values, duplicates, mismatched IDs, wrong statistic and post-close data. Accept a fresh authenticated BRTI-shaped mock, including one equal to target. Show proxy fallback remains unverified. Changing a future label cannot change a decision. |
| `tests/test_kxbtc15m_live_readiness.py` and new `tests/test_kxbtc15m_input_integrity.py` | Mock market and CF responses with fixed clocks and temporary roots. Cover wrong ticker, mixed envelopes, partial data, stale snapshots, missing or inferred times, expiry, late receipts, explicit false with a trusted name, forged true with a proxy, legacy rows and repeated observations. Verify rejection through report, envelope, day count, candidate and fill flags. Assert no extra fetch, clock mutation outside test roots or execution authorization. |

Two current tests expressly accept a source name alone (`test_counts_as_edge_evidence_by_source` and `test_cascade_prefers_cf_brti_over_spot`). Retain the source precedence and positive cases with complete mock evidence, then add negative tests for the former shortcut. Keep the fixture override test isolated from non-fixture readiness. Do not relax assertions, suppress failures or change trading thresholds to obtain a pass.

**Acceptance requires** all four reproduced failures to be fixed, qualified inputs to retain correct prices and decisions, unqualified inputs to fail closed with reasons, and no verified status gained through a weaker consumer. No change to historical records, strategy settings, paper clocks, ledger contents, observer process or hourly behavior. Keep `approved_for_execution=false` everywhere.

### Assumptions and rollout risks

1. The original market fixture has no displayed sizes or independent receipts. It proves the arithmetic bug only. Use a separate, explicitly synthetic qualified fixture for price equivalence. Never infer missing size or source freshness from the fixture clock.
2. [Kalshi’s market listing](https://docs.kalshi.com/api-reference/market/get-markets) includes market metadata and top-of-book fields. Confirm which fields actually establish quote time, bilateral size and BRTI time units from approved schemas or sanitized samples. A recent response or generic `updated_time` alone cannot prove exchange quote age. If these facts are unavailable, report unknown and abstain. This may suppress many or all new eligible signals until PR 2. Report the impact before activation. Do not silently add a request or loosen the gate.
3. Proposed upper bounds for initial offline tests are 30 seconds of source age and 5 seconds between feed receipts, drawn from P1. Reject future or late inputs. Freeze the actual per-feed age, skew, tick precision and timestamp policy before any trial. No reuse of P1’s unknown-time allowance for verification.
4. Audit past fallback use only where original, timestamped raw input survives. Distinguish confirmed, ruled out and unknown. A normalized price alone cannot prove fallback. Keep any corrected replay in a new namespace. Do not rewrite ticks, verdicts, labels or published counts. Never hot-swap the running observer’s input during its frozen comparison.

## Dependency map for later decisions

These are proposals. Each needs its own scope and approval. Any new collection or trial also needs a separate start decision.

| PR | Depends on | Deliverable and release condition |
|---|---|---|
| 2 · Capture and replay | 1 | Diagnose repeated expired discovery and sleep gaps. Require authoritative UTC windows, clear state on rollover and bound retries. Test restart, DST and expired responses. Record an opt-in versioned stream independently of the browser, with source and receipt times, deduplicated trades, ordered book snapshots and deltas, invalidation on gaps and resnapshot. Replay must match a truncated archive at each cutoff. Before depth claims, repeat a separately approved 48-hour P1 with ≥183/192 windows and ≥95% bilateral depth among timely verified pairs. Report outages and one-sided samples separately. |
| 3 · Repricing and distance | 1 + 2 | Observe `gap60 = Δ60(YES midpoint) − Δ60(independent BTC probability)` on the same ticker with backward receipt-time matching at both endpoints. Report age, skew, lookback and spread. A 9-point move against 3 gives +6 points. Test persistence and reversal. Compare normalized target distance using earlier realized volatility against the 55% baseline. Keep the active decision unchanged. |
| 4 · Additional indicators | 2 + 3 | Enable the remaining-average calculation only with verified rules, cadence, rounding and complete samples. Require complete deduplicated trades for signed 60-second taker flow. Measure liquidity and five-contract VWAP separately. Reset Coinbase spot VWAP at contract open. Return null with reasons for unsupported inputs. Each optional feature can be disabled independently. |
| 5 · Signal Research view | Stable 2–4 schemas | Read-only loopback panel with probability and dollar axes, coverage, source ages, reasons and matched comparisons. Protect Connected, Demo, Replay and tracker isolation. Verify keyboard, narrow screens, offline behavior, reconnection, no look-ahead and screenshots. The panel can be disabled independently. |
| 6 · Locked evaluation | 1–3 and a registered cohort. 4 and 5 optional for the primary test | Before outcomes, freeze dates, versions, hashes, exclusions, fees, latency, partial-fill policy and training cutoff. Select the last valid observation received by five minutes before close for each contract. Repeat at ten minutes, three minutes and 45 seconds remaining for diagnostics. Never substitute a later tick. Record every scheduled window, including misses and abstentions. Require at least 14 verified calendar days and 50 settled labels for non-fixture Phase A. Retain its other diagnostics. |

Compare A (midpoint), B (independent probability), C (both) and D (C plus gap60) on identical eligible contracts. Use the same model family and regularization for C and D. Match finalized outcomes by ticker, close and target, keeping conflicts pending. Split chronologically by contract with separate fit, calibration and untouched test days. Use only labels available at fit time. Report paired Brier D minus C with whole-UTC-day resampling, calibration, log loss, coverage and stability. A negative difference favors D. An interval including zero is inconclusive.

Assess next-quote RMSE, settlement payout and observed early exits separately. For paper fills use one attempt per strategy and contract, the first eligible post-latency ask at displayed size and a later bid for early exits. Verify series fees, overrides and rounding before registration. Charge costs once, label the legacy 2¢ scenario and stress delays and 1¢ adverse moves per leg. Report misses, unresolved exposure, net per scheduled window, drawdown and worst loss. Require separate positive after-cost evidence before proposing any paper rule change. No result authorizes live trading.

## NorthStar delivery record

### Required Capabilities

Python service development, precise price handling, data provenance, reproducibility, TypeScript fixture parity, test automation, security review, evidence capture, rollback and GitHub delivery. The planner flagged the work as security-sensitive. Its generic training task is limited here to input integrity. No model fitting or feature experiment belongs in PR 1.

### Reusable Capabilities Found

NorthStar’s capability registry and planner ran locally for `btc15-signal-integrity`. Relevant matches include `security-review`, `dependency-supply-chain`, `implementation-planning`, `python-ml`, `testing-validation`, `node-engineering`, `github-integration`, `pull-request-preparation` and `autonomy-budget`.

**Capability gaps** — None reported by the matcher. Data availability and feed semantics remain open as described above.

### Technology Intelligence Candidates

The planner used its stub provider. No candidates, new dependencies, paid feeds or external services are proposed. TrendSpider remains optional visual context outside PR 1.

### Task Graph and Proposed Agent Configuration

The First Mate owns discovery → contract design → regression tests → input and consumer fixes → validation and adversarial review → documentation and PR preparation. Generated profiles are advisory. No delegation or live process changes.

After explicit approval, recheck the default SHA, re-evaluate upstream changes and create a new issue linked to #31. Create `fix/<issue>-btc15-signal-integrity`, rollback tag `rollback/pre-btc15-signal-integrity` at the pinned base and an isolated worktree. Carry the approved plan into that worktree’s root `IMPLEMENTATION_PLAN.md`, preserving prior approvals in history. Record approval, issue, SHA and rollback reference there. Never branch from this older checkout.

### Autonomy Budget

Use the BTC / 15 limits recorded for #43 and the research validation precedent in #39. Proposed PR 1 ceiling is **8 implementation iterations, 2 failed validation cycles, 360 active minutes and $0 incremental purchases**. No prior budget or authorization carries over. This pass used zero implementation cycles. At approval initialize `.agent/budgets/btc15-signal-integrity.md` from the installed template and log cycles, failures, elapsed time and estimated cost. Stop at any limit, scope expansion, destructive operation or unresolved high security risk. Write `.agent/evidence/btc15-signal-integrity/BUDGET_STOP_REPORT.md` and request a Captain decision. Never raise limits automatically.

### Evaluation Strategy

Follow `TESTING.md` and `docs/EVIDENCE_MATRIX.md` for library/API and security-sensitive changes.

1. Run targeted regressions, changed-file Python compilation, `git diff --check` and `python3 -m pytest tests/ -q` in the isolated worktree. Use temporary roots, fake clients and fixed clocks. Run a fixture-only end-to-end check from market and BRTI responses through the report, consumer flags and terminal parity. Verify deterministic output, no writes to real state and no network access to providers.
2. Verify the lockfile and installed Node version, then run `npm --prefix terminal ci`, `npm --prefix terminal run lint`, `npm --prefix terminal test`, `BTC15_OFFLINE=1 npm --prefix terminal test`, `npm --prefix terminal audit` and `npm --prefix terminal run build`. Exercise the documented isolated browser fixtures for changed display behavior, including keyboard, narrow screens and screenshots. No UI redesign or production deployment. Smoke-test the isolated build only.
3. Perform NorthStar adversarial review of quote side, timing leakage, invalid numbers, forged provenance, fixture escape, consumer agreement, credentials and rollback. Inspect the final diff and sanitized evidence under `.agent/evidence/btc15-signal-integrity/`. Keep raw captures, ledgers, personal paths and secrets out of published artifacts. Update `DECISIONS.md`, `PROJECT_CONTEXT.md`, `TESTING.md`, `PROGRESS.md`, `README.md` and `CHANGELOG.md` as applicable. Report SHA, changed paths, tests and skips, risks, rollback and next decision. Prepare the PR for Captain review. No merge or deployment.

### Rollback and Learning Plan

Revert only PR 1 on a review branch using the pinned checkpoint for comparison. Verify the prior fixture output and backwards reading of old reports. Quarantine suspect derived output by version and digest, preserving all originals. Keep new research decisions disabled if reverting would restore the known defects. No database migration, job reload, paper-clock reset or observer restart is required.

Retain the planning record, `resolve.json`, `task-graph.json`, `manifests.json` and `sections.md` in the NorthStar control workspace under `.agent/plans/btc15-signal-integrity/`. After implementation, link the issue, branch, tests and PR and carry unresolved data gaps into the next plan.

## Approval Boundary

**Approved by the Captain on December 13, 2026 (Central)** with “Approve PR 1 and proceed.” Approval covers PR 1 only. No live orders, order clients, wallets, scheduled job changes, observation starts, deployment or later PRs are authorized.
