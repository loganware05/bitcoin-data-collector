# BTC / 15 · Forward experiment monitor

**Status — COMPLETE**

The Captain approved this plan on December 13, 2026 with “Approve and Proceed”.

**Plan ID** `btc15-forward-results`
**Target** `loganware05/bitcoin-data-collector`, terminal application. Default branch `cursor/kalshi-live-decision-system` at `a91cbda` during discovery. Issue [#51](https://github.com/loganware05/bitcoin-data-collector/issues/51). Rollback tag `rollback/pre-btc15-forward-results`. The previous tracker shipped through #49 and #50.

## Delivery

Implemented and verified in `feature/51-btc15-forward-results` on December 13. The local monitor was switched to the verified production build and the existing ledger was preserved. See [validation and rollback](docs/evidence/btc15-forward-results/README.md). The approved scope below is retained for review.

## Goal

Let the Captain monitor the three running research strategies without leaving BTC / 15. The existing Connected paper view shows the terminal's own simulated positions and benchmark. A separate local worker publishes the seven-day experiment in atomic summary and trade files. The new view will keep those populations separate.

## What appears in the terminal

1. In **Connected → Paper results**, provide a clearly labeled **Forward experiment** view alongside the existing tracker. Keep one-click access to the tracker, benchmark and history. Use the terminal's visual language, a compact desktop comparison and a narrow-screen layout without page-wide scrolling.
2. Show all three strategies together. Name them Original momentum, 3–8 minutes left, and Signal-price cap. Show signals, waiting, missed, open and closed positions, wins, losses, direction accuracy, win rate and realized net after fees. Distinguish an unavailable metric from a real zero, especially before the first settlement. Never add overlapping strategies into one portfolio total.
3. Show the run phase and dates, latest update and sample age, completed versus scheduled markets, limited coverage and missing markets. Distinguish a stale worker from a delayed feed, and a finished run from an outage. Keep the last good snapshot visibly dated on a transient error. Reset data immediately when leaving local Connected mode.
4. Let the user inspect recent positions by strategy with side, market, signal ask, fill, fee, status, miss reason, settlement and realized result. Plot cumulative realized net for each strategy on the same time axis with an accessible table. Use only closed positions, preserve pending entries and provide an empty state.
5. Refresh approximately every ten seconds without requiring a page reload or manual import. The experiment must remain inspectable when the current market has no signal.

## Data path and safeguards

- Add a read-only, no-store endpoint under the existing Express collector bridge and its allowed endpoint list. Keep the loopback, origin and shared-preview controls. Expose a bounded typed snapshot only to the local Connected terminal. Add no write, restart, trading or configuration endpoints.
- Select the running experiment from a server-side directory setting or an unambiguous local run beneath the private research directory. Never accept a browser-supplied path. Require explicit selection if discovery is ambiguous. Avoid machine-specific paths in committed files. Preserve custom-root isolation and explicit offline/privacy options. Demo, Replay, remote proxy and shared previews must not expose local research.
- Read only the worker's published summary and trade exports. Reject unsafe links, oversized inputs, invalid values and unexpected schemas. Validate identities, timestamps, run bounds, quantities, statuses, counts and closed totals. The worker replaces its files separately. Retry or show a dated warning on disagreement, without presenting mixed generations or hiding the existing tracker.
- Add cancellable React polling, scoped display types and a focused comparison component. Do not modify the worker, strategy thresholds, account permissions, daily clocks, monitor schedules, either SQLite ledger or the historical evidence. No new data collection or external requests. Use synthetic fixtures in tests and published evidence.

## Evidence and delivery

After approval, create and link an issue, a feature branch, a rollback checkpoint and a dedicated worktree from the current remote default. Copy this approved plan into that worktree. Use the existing project workflow for implementation, adversarial review, documentation and a pull request. The First Mate performs these workstreams directly.

- Verify parsing, precision, stale and missing data, mixed generations, malformed inputs, disallowed endpoints, empty results and simultaneous observations using unit and integration tests. Check that the three rows and trade list match the actual local exports without modifying them.
- Validate the production build, type check, terminal suite, dependency audit, end-to-end switching between views and modes, keyboard and screen-reader semantics, contrast, and desktop and mobile screenshots. Inspect the result with a separate test instance that cannot start a second paper tracker.
- Document the connection, freshness rules, privacy, troubleshooting and rollback. Start the updated local terminal on the existing loopback address after verification. Confirm server identity before replacement, keep one tracker active and leave the experiment process alone. Smoke-test the live display and preserve its state. Prepare the PR and leave merging to the Captain.
- Rollback by returning to the previous terminal build and restarting only its server. The private experiment and paper ledger need no migration. Keep all research files intact.

## Autonomy budget

Eight active iterations, 360 active minutes, no paid services. Track iterations, validation failures, time and costs under `.agent/budgets/btc15-forward-results.md`. Stop at a limit and write the budget report under `.agent/evidence/btc15-forward-results/`.

## NorthStar planning record

The capability planner found no gaps. Its generated proposals are retained in the NorthStar control workspace alongside the original plan. The implementation scope and solo assignment above govern this task.

## Required Capabilities

Inferred from the objective and repository context.

- react-component-development
- typescript-ui
- component-testing
- keyboard-navigation-review
- node-api-development
- auth-boundary-enforcement
- request-validation
- server-integration-tests
- screen-reader-review
- color-contrast-check
- accessibility-evidence-capture
- unit-test-execution
- integration-test-execution
- definition-of-done-validation
- validation-evidence-capture
- github-issue-create
- github-pr-create
- pr-description-assembly


**Domains** react, node, accessibility, test, github

## Reusable Capabilities Found

Approved Compass Skills ranked for this objective (deterministic matcher).

| Skill | Score | Notes |
|---|---:|---|
| `accessibility-review` | 0.4 | lifecycle_stage=0.15 |
| `node-engineering` | 0.4 | lifecycle_stage=0.15 |
| `testing-validation` | 0.4 | lifecycle_stage=0.15 |
| `react-engineering` | 0.375 | lifecycle_stage=0.15 |
| `github-integration` | 0.35 | lifecycle_stage=0.15 |
| `pull-request-preparation` | 0.325 | lifecycle_stage=0.15 |
| `autonomy-budget` | 0.3 | lifecycle_stage=0.15 |
| `capability-planning` | 0.3 | lifecycle_stage=0.15 |
| `implementation-planning` | 0.3 | lifecycle_stage=0.15 |
| `playwright-browser-validation` | 0.3 | lifecycle_stage=0.15 |
| `security-review` | 0.3 | lifecycle_stage=0.15 |

### Capability Gaps

No capability gaps detected for the inferred requirements.

## Technology Intelligence Candidates

No external candidates were queried or required.

## Task Graph

The proposed sequence is task-discovery → task-architecture → task-impl-frontend → task-impl-backend → task-validation → task-security-review → task-documentation

| Task ID | Objective | Dependencies | Parallelizable |
|---|---|---|---|
| `task-discovery` | Discover repository structure, tooling, risks, and conventions | — | no |
| `task-architecture` | Define components, contracts, data changes, and rollback strategy | task-discovery | no |
| `task-impl-frontend` | Implement frontend/UI changes for the approved scope | task-architecture (hard) | yes |
| `task-impl-backend` | Implement backend/API changes for the approved scope | task-architecture (hard) | yes |
| `task-validation` | Run applicable validation layers and capture evidence | task-impl-frontend (symlink), task-impl-backend (symlink) | no |
| `task-security-review` | Review security-sensitive changes for auth, secrets, and injection risks | task-impl-frontend (symlink), task-impl-backend (symlink) | yes |
| `task-documentation` | Update project memory docs and completion records | task-validation, task-security-review | no |

See `.agent/plans/btc15-forward-results/task-graph.json` in the control workspace.

## Proposed Agent Configuration

The First Mate handles discovery, architecture, frontend, backend, validation, security review and documentation. The proposed profiles remain advisory in `manifests.json`.

## Evaluation Strategy

Check the reproducibility of the capability rankings, inspect the proposed profiles and verify the acceptance criteria and runtime evidence above.

## Learning Plan

Preserve `resolve.json`, `task-graph.json`, `manifests.json`, and the final test and issue references with the plan.

## Approval Boundary

**Implementation must not begin until the Captain explicitly approves this plan.**

Machine-generated capability matches and agent manifests are **proposals** only. The Captain may approve, revise, or reject before any product implementation proceeds.
