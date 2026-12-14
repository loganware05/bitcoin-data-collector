# BTC / 15 PR 6 · Locked paper validation

NorthStar #63 · December 14, 2026 · Base 2bb716f

**Verdict: no empirical conclusion.** The [synthetic test record](synthetic.json) exercises mechanics only. Its 192 scheduled test windows contain eight eligible observations, seven settled labels and one pending label. The other 184 windows stay in the denominator. Neither simulated profits nor forecast differences from these invented inputs estimate real performance.

No observation trial was registered or started for real markets. The previous [P1 miss](../kxbtc15m-depth/CAPTAIN_PACKET.md) remains in force. A fresh trial requires a separate Captain decision, verified data access and fee evidence, and an independently retained prospective registration. No evaluation can enable trading.

## Register before outcomes

Run from a clean checkout with Python 3.12 and the repository dependencies. Keep all real inputs, outputs and locks outside the repository in private storage. These commands describe offline operation only. No network or broker client is involved.

```sh
python3 kxbtc15m_validation.py register "$LOCK" --source journal --fees "$TERMS" \
  --dates "$START" "$CALIBRATION_START" "$TEST_START" "$END" "$LABEL_CUTOFF"
python3 kxbtc15m_validation.py score "$LOCK" --pin "$RETAINED_SHA256" \
  --labels "$LABELS" --journals "$JOURNAL_ONE" "$JOURNAL_TWO" > "$NEW_REPORT"
```

Use five strictly increasing timezone-aware UTC midnights. The first four delimit training, calibration and untouched evaluation, end exclusive. The fifth is the exclusive deadline for test labels. The first date must be in the future for journal registrations. Keep the printed canonical SHA-256 in a dated independent record before collection. The lock is created exclusively. It binds dates, source, fees, hypothesis, hypotheses designated exploratory, policy, scoring code and runtime versions. The pin detects edits but cannot independently prove registration time or authenticate a supplied archive. Never regenerate a pin to bypass a mismatch.

The scorer requires the same code and runtime, the original pin, a passed scoring cutoff for journal runs, and stopped, checkpointed [v1 archives](../btc15-capture-replay/README.md). Pass as many files as needed. Duplicate runs, shared windows, cross-window ticker reuse, fixture mixing and changes during reads are rejected. Journal SHA-256s, run IDs, collector revisions, configuration hashes and the label file digest are returned. Retain inputs and the full report together. Keep all exploratory reruns separately identified.

## Evidence contract

Use a label object with `source` matching the registration and a `rows` array. Each authoritative row must carry contract_ticker, target_price, timestamp equal to close, status finalized, settlement_index_source kalshi_api, kalshi_result yes or no, finalized_at and received. Use timezone-aware timestamps. An optional outcome_up must agree. The older label export alone lacks availability evidence. Never guess receipt time. Conflicts stay separate from pending results. Training labels must have been received before calibration starts. Calibration labels must have been received before testing starts. Later information cannot revise either fit.

A fee file records series KXBTC15M, verified true, a retained reference, type quadratic, rounding centicent, a positive multiplier and an events object keyed by exact contract ticker. A null value means an explicit check found no event override. A positive value replaces the default. An absent ticker blocks fee-dependent attempts. Journal registration requires event evidence. Local assertions are not independently authenticated. Unsupported fee types or rounding need a new reviewed specification.

For a future run verify the [series terms](https://docs.kalshi.com/api-reference/market/get-series), [event terms](https://docs.kalshi.com/api-reference/events/get-event) and [applicable fee schedule](https://kalshi.com/fee-schedule). The implemented scenario uses the [published quadratic fee formula](https://kalshi.com/docs/kalshi-fee-schedule.pdf), rounding the sum of position cost and fee upward to $0.0001 per full leg. No assumption is made that these terms apply to an unverified contract. It does not model account-level cash adjustments, rebates or queue priority.

## Frozen analysis

- Enumerate 96 UTC quarter-hours per day by contract open. The primary checkpoint is 300 seconds before close. Independently fitted diagnostic checkpoints use 600, 180 and 45 seconds. Each contract belongs to one phase. Missing observations and exclusions remain explicit.
- Select the last eligible point available by the checkpoint. Preserve [PR 3](../btc15-repricing-distance/README.md) identity, session, 30-second source age, five-second receipt skew and backward 60-second divergence checks. Require fresh source data at the scheduled cutoff. No later substitution or interpolation.
- A is the YES midpoint. B is the independent BTC settlement estimate. C uses both levels. D adds gap60 converted from percentage points to a fraction. Fit C and D using the same L2 logistic estimator with C equal to 1. Fit a second logistic sigmoid on the intervening calibration logits only. Require both classes at both stages. No hyperparameter search, alternate fallback or evaluation-day fitting.
- Score all four on identical settled test contracts. Report Brier, natural log loss clipped at 1e−15, probability deciles with mean forecast and observed rate, weighted absolute calibration error, phase counts, missing inputs and matched coverage. The primary contrast is D minus C Brier. Resample whole UTC days with replacement 2,000 times using seed 6301 and recompute the paired contract-weighted difference. The 2.5th and 97.5th percentiles form the interval. Fewer than two days or an interval touching zero is inconclusive. Inspect stability by day, spread, earlier volatility and time remaining.
- Next-quote RMSE uses each model probability minus the current midpoint as its forecast of the change to the 60-second midpoint. The current midpoint cancels in the error. The first eligible book at or after that horizon must arrive within five seconds and before close. The 45-second checkpoint has no such target. Early liquidation uses an observed bid. Settlement uses the authoritative binary payout.

## Isolated paper assumptions

At the primary checkpoint select the side with the largest positive expected net after the displayed ask and one entry fee. Otherwise record NO TRADE. Each model and scenario gets at most one attempt per contract. Require five contracts at the first eligible displayed ask at least one second after the scheduled signal, within five seconds of that latency. The delayed case waits three seconds. Thin size or an impossible price misses without searching for a better book. No midpoint execution or second spread deduction.

The adverse case debits one extra cent at entry and one at exit. The legacy reproduction alone uses two cents per contract per traded leg. Early liquidation requires size at the 60-second bid. Compute settlement independently with no liquidation fee. Report attempts, quantities, misses, unresolved counts, closed net, realized net per scheduled window, chronological drawdown, worst loss and best/worst pending settlement payouts. No closed observations means null net. Missing inputs are never wins.

The optional comparisons array uses the [PR 5 format](../btc15-signal-panel/README.md). Only the primary base scenario has paper fields. Forecast counts cover matched labels, while net covers closed fills only. Inspect the separate fill denominators before interpreting any comparison. Mark fixtures synthetic. No automatic publication occurs.

Non-fixture 14-day and 50-label floors are eligibility checks only. The scorer uses distinct eligible primary days and matched labels conservatively. Existing Phase A, depth, safety and readiness diagnostics remain independent. Stable unseen improvement and separately positive after-cost evidence would still require human review. No strategy change is proposed.

## Rollback

Stop invoking the offline commands. Archive the registration, pin, stopped inputs and reports. Revert this PR if needed. The local checkpoint is rollback/pre-btc15-locked-validation. No database migration, clock change or deployment rollback is required.

## Verification record

Compilation, staged whitespace checks, 10 focused tests and all 237 repository tests passed. The two existing datetime warnings came from pytz and dateutil. The CLI integration test registered a temporary fixture lock, refused overwrite, scored twice and compared every output byte. Reversing the journal argument order produced the same result. The suite checks outcome availability at both fit boundaries, last valid selection, missed thin fills, delayed fills, adverse prices, fees, gaps, payout bounds and paired resampling.

NorthStar review btc15-63-final raised four static-index warnings for paper, provider, research and study. Direct Python imports and execution verified all four aliases. The synthetic registration pin and its code hashes matched the final source. Security inspection found no broker calls, credentials, private paths or ledger mutations. Browser, UI and deployment tests do not apply to this offline Python change.

To reproduce the example, use the fixture function in [the integration tests](../../../tests/test_btc15_validation.py) with a fresh temporary directory. It defines the exact UTC dates, terms and synthetic data. Newly created journals receive random run IDs, so compare the aggregate bands across independent fixture generations. Preserve the original inputs for byte-level reproduction.
