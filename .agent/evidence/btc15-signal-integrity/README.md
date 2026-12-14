# BTC / 15 input integrity · #53

NorthStar PR 1 · Base `6f26970d` · Offline validation December 14, 2026 UTC

## Verdict

The two controlled failures are fixed. A missing ask can no longer become the opposing ask’s complement, and a strike alone cannot supply an index. No statement about frequency in historical data, forecast quality, paper profits or live readiness follows from these tests.

**Hold activation.** No live data was collected. The existing listing adapter has no demonstrated quote-specific timestamp. A payload containing only `updated_time` is insufficient. The monitor may therefore report NO TRADE for every market and no new verified days. Confirm timestamp semantics, size coverage, authenticated BRTI response shape and observation cadence before any separately approved trial. Keep the running observer on its original inputs.

## Controlled observations

At the fixture cutoff of 2026-11-14 15:20 UTC with synthetic P(YES) of 39% and the existing 2¢ fee, the original complete quotes gave 7¢ NO edge. Omitting the NO ask raised this to 13¢ and BUY NO. Omitting YES substituted 48¢ for 54¢. The raw fixture has no displayed sizes or quote-specific time. The corrected engine abstains on all three, with null edges. On a separate qualifying synthetic snapshot, the complete, either missing and both missing cases all produce YES/NO asks of 54¢/52¢, a 6¢ spread and modeled edges of −17¢/+7¢. All return NO TRADE. The positive YES boundary and a qualified simulated fill also pass.

A strike-only payload of 65,586.65 now returns unavailable. An independent, fresh mock BRTI observation equal to the target qualifies. A tagged file, numeric override, future observation, wrong instrument and false evidence flag do not. Tests also cover duplicate and conflicting receipts, legacy inputs and mixed ticks. No old ticks or label sets were rescored. Normalized historical prices alone cannot identify prior fallback use.

## Validation record

Python 3.12.5, Node 22.17.0. No test thresholds lowered. Four new tests reproduced their expected failures before implementation. The first full implementation run found a wall-clock mismatch in the fixed-clock monitor test (163 passed, 1 failed). The monitor now passes its decision time explicitly. A subsequent run passed 166 tests and the final suite includes the additional client error-path check.

| Command or check | Final result |
|---|---|
| `python3 -m py_compile` on changed Python modules and KXBTC15M tests | Passed |
| `PYTEST_DISABLE_PLUGIN_AUTOLOAD=1 python3 -m pytest tests/ -q --tb=short` | 167 passed, no skips. Two upstream datetime deprecation warnings. |
| `npm --prefix terminal ci --no-audit --no-fund` and `npm --prefix terminal run lint` | Clean installation and type check passed |
| `npm --prefix terminal test` and `BTC15_OFFLINE=1 npm --prefix terminal test` | 46 passed per profile, no skips |
| `npm --prefix terminal run build` and `npm --prefix terminal audit` | Production build passed. Zero reported vulnerabilities. |
| `python3 terminal/tests/collector_browser.py <temporary-output>` and the same command with `--feeds` | Both passed twice with installed Chrome via CHROMIUM_PATH after the bundled Chromium launch failed. Node printed its experimental SQLite notice. |
| Review and rollback | Checked the staged diff, direct imports, paper-only flags, consumer attribution, privacy and checkpoint. No dependency, schedule, strategy file, tracker or observer changes. |

The browser profiles used separate loopback ports, temporary ledgers, fixed clocks, local monitor reports and mocked public data. They covered stale state, update, keyboard dismissal, mobile layout, export, Replay, mode isolation and fixture-only tracker/experiment views. Inspected [desktop](connected.png) and [mobile](mobile.png) captures. The reason is visible as text and both edges are unavailable when timestamps are missing. No new controls or visual encoding. No production smoke, deployment, signed network request or trial was authorized.

## Security and NorthStar review

The hermetic NorthStar specialist review and indexed boundary check covered the Python, TypeScript, test and documentation changes. No GitHub review was posted. Six static import warnings were checked directly. The aliases `sample` and `report` both resolve to `OPENING_FIXTURE_REPORT`, `scanner` resolves to the hourly module, both ticker constants import correctly and `_clamp_poll(0)` returns 5. The suites also exercised these imports. These are index limitations. A broad-catch warning prompted narrower request error handling. The pre-existing private-key initialization fallback continues to disable authentication on load failure and now omits exception details. The placeholder style finding had no evidence. No outstanding confirmed defect from this review.

The signed endpoint is limited to the configured production Kalshi origins for this observation path. Failure details exclude headers, key paths and request text. Tests use generated keys and transport mocks. The source label and observation ID are insufficient on their own. Consumers recheck the evidence at decision time. The ID supports deduplication and provides no cryptographic authentication of local files. Only trusted monitor output belongs in the decision directory. Fixture switches cannot make reports eligible. The validation summary uses the live harvester envelope for the label floor. Historical studies and the P1 scorer keep their former definitions.

## Rollback

Revert this PR on a separate review branch and compare with `rollback/pre-btc15-signal-integrity` at `6f26970d`. Re-run the original fixed-clock fixture and check legacy report readability in isolation. The original defects can return with the previous code, so keep new research disabled. Quarantine derived version-one results by digest if needed. Retain originals. No state migrations, clock resets, process restarts or deployment steps were performed.
