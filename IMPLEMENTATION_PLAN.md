# BTC15 research clock reliability

**APPROVED by Captain 2026-12-16 Central** · NorthStar · btc15-clock-resilience · Follow-up to [trial #65](https://github.com/loganware05/bitcoin-data-collector/issues/65)

## When to begin

Prepare now. Begin implementation only after Captain approval and documented closeout of #65. The fixed end is December 16, 2026 at 20:30 UTC. Confirm the writer has stopped, archive hashes and replay results are preserved, and any failed closeout has been documented and dispositioned. A timer expiring alone is insufficient. Never patch, reopen or extend the trial. Preserve uncovered windows even if the trial fails.

Review the closeout against this plan before coding. If it materially changes the diagnosis or required thresholds, return a revision to the Captain. Otherwise create a follow-up issue, tag a rollback checkpoint, and use an isolated feature branch and worktree off the then-current default branch. Reference baseline f2a09e0. No deployment, live network experiments, trial launch, trading changes, model integration, operating system clock updates or changes to existing observers are authorized.

## Evidence and goal

On December 15 UTC, the final good check before the outage was 03:39:51. Thirty successive checks accepted zero sources. The audit gap ran from 03:54:48 to 04:09:03. The current harness probes three providers serially, discards error detail, exits when trust expires and advertises recording before initialization. Timings suggest timeouts. They cannot establish why each probe failed. Simultaneous provider failure may still cause a necessary pause.

Keep acquisition off the event loop, preserve every existing trust check, make interruptions explainable and never display healthy recording without a fresh heartbeat. This clock describes research capture only. It does not certify the separate forward experiment, market feed or paper decisions.

## PR A — bounded sampling and evidence

1. Separate the future operator from the frozen local observe.py and supervisor.py. Build a version-controlled Python clock module with injected monotonic time, wall time and probe runner. Reuse the clock injection points in kxbtc15m_capture.py and the ordering guard in kxbtc15m_research.py. Document the wiring for a new, hash-pinned operator. Never commit the local harness wholesale, private configuration or trial data.
2. Run one read-only SNTP probe per approved Apple, Cloudflare and Google source concurrently on a background worker. Use fixed executable and arguments, no shell or time-setting flags. Keep the two-second client timeout and four-second process limit. Use a shared monotonic deadline, reap children and discard late results. No overlapping rounds or blocked market reads. Publish one immutable snapshot at completion.
3. Preserve the 180-second healthy cadence, finite absolute offset below 1 second, finite nonnegative uncertainty below 150 ms, at least two distinct acceptable providers, and spread strictly below 40 ms across all accepted samples. Use their median. Never cherry-pick two when three accepted sources disagree. Invalid rounds cannot refresh the last good timestamp. At most 900 seconds of trust, measured monotonically. Never fall back to unverified wall time.
4. Record one bounded, owner-only entry per round with schema version, round number, source aliases, duration, offset and uncertainty when valid, result categories, consensus, sample age and transition reason. Distinguish deadline, process error, parse error, quality rejection, disagreement and insufficient samples. Only name a network cause when measured. Exclude raw output, commands, host addresses, credentials, market details and private paths. Keep diagnostics separate from the journal. Fail closed if required evidence cannot be recorded.

## PR B — recovery and status

1. Start in Checking. Report Recording only after consensus, operator initialization and a confirmed journal heartbeat. A failed refresh with unexpired trust shows Degraded and the age of the last good sample. Proposed retry delays are 30, 60, 120 and then 180 seconds, capped at the fixed end. One retry owner, no tight supervisor loop. A successful round resets backoff.
2. At expiry, absent initial consensus, backward corrected receipt time, or an unsafe clock discontinuity, block writes immediately, invalidate pending data and close the active feed. Do not clamp, relabel, backfill, or extend time. Check elapsed time across suspend and resume. Revalidate on ambiguous discontinuities. Keep the original registration, disk, stop and end guards independent of recovery. A bad clock must never postpone the hard stop.
3. Resume only on fresh consensus, a timestamp at or after the last committed receipt and a new subscription and book snapshot. Record the interruption and resumption in the audit trail. Reuse existing replay-compatible reset markers. Preserve journal ordering and duplicate protection. Retain the last failure across process restarts. An expired registration stays stopped.
4. Publish a small, atomic, versioned status file with separate clock state, recorder state, heartbeat age, last successful check, accepted source count, maximum spread, last failure and next retry. A crashed writer cannot leave a permanently healthy status. No SQLite access from monitoring.

## PR C — local dashboard

Expose an optional read-only clock summary through the existing local collector capability list in terminal/server/collector.ts. Read only an explicitly configured, bounded regular file under a trusted directory. Reject symlinks, malformed or future-dated values, wrong runs and stale status. Do not accept paths from a browser. No raw logs or source-level diagnostics over HTTP.

Add “Research clock” near the Connected header with text, icon and accessible detail. Show Checking, Healthy, Degraded, Paused, Unavailable or Ended. Show the age and source count, plus a reason and retry time where applicable. Require an advancing heartbeat within 30 seconds for healthy recording against the existing 10-second heartbeat cadence. Refresh every 10 seconds while visible, expire stale results locally and cancel outstanding requests on mode changes. Hide when unconfigured, offline, in Demo or Replay. Preserve paper signals and tracker behavior.

## Acceptance and rollback

- With deterministic clocks and stub processes, demonstrate that three stalled probes consume one deadline plus bounded cleanup, targeting at most 4.5 seconds on the reference test host. Verify no leaked children, no stale late result, and continued ingestion while trust remains valid. Compare with the serial baseline. Do not promise better coverage during a total outage.
- Exercise two good sources plus one timeout, one accepted source, three-way disagreement, malformed/nonfinite values, exact thresholds, wall-clock jumps, suspend, failed writes, restart, stale heartbeat, rollover and stop during recovery. Replay the incident sequence offline. Require zero writes outside trust, no timestamp regressions, no duplicate events, one clean recovery and an unchanged scheduled end. Reproduce replay twice on synthetic journals. Keep 183/192 windows and 95% bilateral depth as separate trial gates.
- Run focused Python tests and the full regression suite, TypeScript checks, production build, normal and offline terminal tests, and synthetic browser checks. Capture desktop and mobile evidence for healthy, degraded, paused and stale states. Check keyboard, screen-reader labels, contrast, redaction, path safety and no execution endpoints. Verify old clients and unconfigured servers still work.
- NorthStar review per PR covers adversarial timing, security, accessibility where applicable, release notes, operator runbook and rollback. Record evidence and a decision before progressing. Revert C, B, A in reverse order for unreleased code. For any future separately approved rollout, disable the new capability and restore the prior pinned release between runs only. Preserve archives and diagnostics. A new collection needs its own approval and registration.

## Autonomy budget

Across the three PRs, allow 8 implementation iterations, 2 failed validation cycles, 360 active minutes and no purchases. Start a NorthStar budget ledger on approval. Stop at the first limit, preserve evidence and write a Budget Stop Report. The generated appendix is advisory. It grants no delegation or execution authority.
## Required Capabilities

Inferred from the objective and repository context.

- react-component-development
- typescript-ui
- component-testing
- keyboard-navigation-review
- playwright-execution
- e2e-testing
- ui-evidence-capture
- node-api-development
- auth-boundary-enforcement
- request-validation
- server-integration-tests
- python-service-development
- ml-training
- ml-evaluation
- experiment-reproducibility
- auth-review
- authorization-review
- secrets-scan
- injection-review
- supply-chain-approval-gate
- screen-reader-review
- color-contrast-check
- accessibility-evidence-capture
- unit-test-execution
- integration-test-execution
- definition-of-done-validation
- validation-evidence-capture


**Domains detected:** react, playwright, node, python, security, accessibility, test

**Security-sensitive:** yes

## Reusable Capabilities Found

Approved Compass Skills ranked for this objective (deterministic matcher).

| Skill | Score | Notes |
|---|---:|---|
| `security-review` | 0.4667 | lifecycle_stage=0.15 |
| `dependency-supply-chain` | 0.4167 | lifecycle_stage=0.15 |
| `accessibility-review` | 0.3667 | lifecycle_stage=0.15 |
| `node-engineering` | 0.3667 | lifecycle_stage=0.15 |
| `python-ml` | 0.3667 | lifecycle_stage=0.15 |
| `testing-validation` | 0.3667 | lifecycle_stage=0.15 |
| `playwright-browser-validation` | 0.35 | lifecycle_stage=0.15 |
| `react-engineering` | 0.35 | lifecycle_stage=0.15 |
| `autonomy-budget` | 0.3 | lifecycle_stage=0.15 |
| `capability-planning` | 0.3 | lifecycle_stage=0.15 |
| `code-structure-cleanup` | 0.3 | lifecycle_stage=0.15 |
| `docker-cloud` | 0.3 | lifecycle_stage=0.15 |
| `github-integration` | 0.3 | lifecycle_stage=0.15 |
| `harness-gc` | 0.3 | lifecycle_stage=0.15 |
| `implementation-planning` | 0.3 | lifecycle_stage=0.15 |
| `ios-engineering` | 0.3 | lifecycle_stage=0.15 |
| `linear-integration` | 0.3 | lifecycle_stage=0.15 |
| `notion-integration` | 0.3 | lifecycle_stage=0.15 |
| `postgres-prisma` | 0.3 | lifecycle_stage=0.15 |
| `project-overseer` | 0.3 | lifecycle_stage=0.15 |
| `pull-request-preparation` | 0.3 | lifecycle_stage=0.15 |
| `repository-discovery` | 0.3 | lifecycle_stage=0.15 |
| `review-fix-loop` | 0.3 | lifecycle_stage=0.15 |
| `source-code-context` | 0.3 | lifecycle_stage=0.15 |
| `worktree-orchestration` | 0.3 | lifecycle_stage=0.15 |
| `agent-skills-packaging` | 0.255 | lifecycle_stage=0.105 |
| `bounded-autonomy` | 0.255 | lifecycle_stage=0.105 |
| `candidate-promotion` | 0.255 | lifecycle_stage=0.105 |
| `code-reviewer` | 0.255 | lifecycle_stage=0.105 |
| `compass-evaluator` | 0.255 | lifecycle_stage=0.105 |
| `context-inodes` | 0.255 | lifecycle_stage=0.105 |
| `embedding-providers` | 0.255 | lifecycle_stage=0.105 |
| `execution-telemetry` | 0.255 | lifecycle_stage=0.105 |
| `experience-routing` | 0.255 | lifecycle_stage=0.105 |
| `experience-skill-training` | 0.255 | lifecycle_stage=0.105 |
| `external-knowledge-ingest` | 0.255 | lifecycle_stage=0.105 |
| `goose-agent-orchestration` | 0.255 | lifecycle_stage=0.105 |
| `hosted-vector-db` | 0.255 | lifecycle_stage=0.105 |
| `knowledge-steward` | 0.255 | lifecycle_stage=0.105 |
| `northstar-connected-routine` | 0.255 | lifecycle_stage=0.105 |
| `package-registry-ti` | 0.255 | lifecycle_stage=0.105 |
| `persistent-role-promotion` | 0.255 | lifecycle_stage=0.105 |
| `procedure-playbooks` | 0.255 | lifecycle_stage=0.105 |
| `security-audit-procedures` | 0.255 | lifecycle_stage=0.105 |
| `skill-learning-loop` | 0.255 | lifecycle_stage=0.105 |
| `skill-lifecycle` | 0.255 | lifecycle_stage=0.105 |
| `technology-intelligence-live` | 0.255 | lifecycle_stage=0.105 |

### Capability Gaps

No capability gaps detected for the inferred requirements.

## Decision Shadow (observe-only)

> Optional DecisionProvider comparison vs the deterministic matcher. Full artifact lives under `.agent/evidence/` only; this section references path/ID. Apply requires `COMPASS_DECISION_APPLY=1` and passing Noul/confidence gates (M43); default remains matcher-only.

*No decision provider run (stub, or both `COMPASS_DECISION_SHADOW` and `COMPASS_DECISION_APPLY` unset).*

## Technology Intelligence Candidates

> **NOT APPROVED FOR EXECUTION** — discovery signals only.

*No external candidates queried (Technology Intelligence provider: stub).*

## Experience Signals

Informational readback from Experience fixtures/stores. **Does not auto-adjust matcher weights** (proposal-only via Skill `experience-routing`).

| Experience | Outcome | Skills |
|---|---|---|
| `exp-fixture-contact-counter` | success | `react-engineering`, `testing-validation`, `accessibility-review`, `capability-planning` |
| `exp-0b8deeb70427` | success | — |
| `exp-0bebb0b3df78` | success | — |
| `exp-40016a04de73` | success | — |
| `exp-40b012af890c` | success | — |

## Knowledge Context

Informational readback from `.agent/knowledge/` (keyword search). **Does not alter Skill rankings or matcher weights.** Populate via explicit `./scripts/ingest-knowledge.sh`.

| Item | Kind | Score | Title |
|---|---|---:|---|
| `know-adr-005` | decision | 0.1579 | ADR-005: V0.2 adds GitHub Stage 1, React/Playwright Skills, and first hooks |
| `know-adr-014` | decision | 0.1579 | ADR-014: Critical hooks are fail-closed; autonomy budgets are ledger-backed (v1.2.0) |
| `know-adr-015` | decision | 0.1579 | ADR-015: P1 phase commands, evidence matrix, multi-runtime pointers (v1.3.0) |
| `know-exp-exp-fixture-contact-counter` | performance | 0.1579 | Experience exp-fixture-contact-counter (success) |
| `know-adr-006` | decision | 0.1053 | ADR-006: V0.3 adds Node and Postgres/Prisma Skills |

## Performance Context

Informational readback from `kind: performance` knowledge items. **Does not alter Skill rankings or matcher weights.** Populate via `./scripts/ingest-knowledge.sh --from-store runs,experience`.

| Item | Outcome | Retries | Title |
|---|---|---:|---|
| `know-exp-exp-fixture-contact-counter` | n/a | — | Experience exp-fixture-contact-counter (success) |

## Procedure Context

Informational readback from `kind: procedure` knowledge items. **Does not alter Skill rankings or matcher weights.** Populate via `./scripts/ingest-knowledge.sh --from-store procedures`.

*No procedure knowledge items matched this objective.*

## Artifact Context

Informational readback from `kind: artifact` knowledge items. **Does not alter Skill rankings or matcher weights.** Populate via `./scripts/ingest-knowledge.sh` (routing/evaluations stores).

*No artifact knowledge items matched this objective.*

## Task Graph

Execution order: task-discovery → task-architecture → task-impl-frontend → task-impl-backend → task-impl-ml → task-validation → task-security-review → task-documentation

| Task ID | Objective | Dependencies | Parallelizable |
|---|---|---|---|
| `task-discovery` | Discover repository structure, tooling, risks, and conventions | — | no |
| `task-architecture` | Define components, contracts, data changes, and rollback strategy | task-discovery | no |
| `task-impl-frontend` | Implement frontend/UI changes for the approved scope | task-architecture (hard) | yes |
| `task-impl-backend` | Implement backend/API changes for the approved scope | task-architecture (hard) | yes |
| `task-impl-ml` | Implement ML/data pipeline changes with reproducible experiments | task-architecture (hard) | yes |
| `task-validation` | Run applicable validation layers and capture evidence | task-impl-frontend (symlink), task-impl-backend (symlink), task-impl-ml (symlink) | no |
| `task-security-review` | Review security-sensitive changes for auth, secrets, and injection risks | task-impl-frontend (symlink), task-impl-backend (symlink), task-impl-ml (symlink) | yes |
| `task-documentation` | Update project memory docs and completion records | task-validation, task-security-review | no |

Machine artifact: `.agent/plans/btc15-clock-resilience/task-graph.json`

## Proposed Agent Configuration

One manifest per task. Reference profiles map to existing `.cursor/agents/` templates.

| Task | Profile | Model class | Skills | Rationale |
|---|---|---|---|---|
| `task-discovery` | `repository-scout` | reasoning-strong | `repository-discovery`, `capability-planning`, `dependency-supply-chain` | Task 'task-discovery' requires [repo-structure-mapping, tooling-identification, convention-discovery]. Reference profile 'repository-scout' with model class 'reasoning-strong'. Selected Skills: [repository-discovery, capability-planning, dependency-supply-chain]. |
| `task-architecture` | `architecture-agent` | reasoning-strong | `dependency-supply-chain`, `capability-planning`, `code-structure-cleanup` | Task 'task-architecture' requires [component-boundary-design, api-contract-definition, migration-rollback-strategy]. Reference profile 'architecture-agent' with model class 'reasoning-strong'. Selected Skills: [dependency-supply-chain, capability-planning, code-structure-cleanup]. |
| `task-impl-frontend` | `implementation-agent` | coding-strong | `react-engineering`, `accessibility-review`, `autonomy-budget` | Task 'task-impl-frontend' requires [react-component-development, typescript-ui, component-testing, keyboard-navigation-review, accessibility-evidence-capture]. Reference profile 'implementation-agent' with model class 'coding-strong'. Selected Skills: [react-engineering, accessibility-review, autonomy-budget]. |
| `task-impl-backend` | `implementation-agent` | coding-strong | `node-engineering`, `autonomy-budget`, `code-structure-cleanup` | Task 'task-impl-backend' requires [node-api-development, auth-boundary-enforcement, request-validation]. Reference profile 'implementation-agent' with model class 'coding-strong'. Selected Skills: [node-engineering, autonomy-budget, code-structure-cleanup]. |
| `task-impl-ml` | `implementation-agent` | coding-strong | `python-ml`, `autonomy-budget`, `code-structure-cleanup` | Task 'task-impl-ml' requires [python-service-development, ml-training, ml-evaluation, experiment-reproducibility]. Reference profile 'implementation-agent' with model class 'coding-strong'. Selected Skills: [python-ml, autonomy-budget, code-structure-cleanup]. |
| `task-validation` | `test-engineer` | coding-strong | `testing-validation`, `playwright-browser-validation`, `accessibility-review` | Task 'task-validation' requires [unit-test-execution, integration-test-execution, definition-of-done-validation, validation-evidence-capture, playwright-execution, e2e-testing, ui-evidence-capture]. Reference profile 'test-engineer' with model class 'coding-strong'. Selected Skills: [testing-validation, playwright-browser-validation, accessibility-review]. |
| `task-security-review` | `security-reviewer` | reasoning-strong | `security-review`, `dependency-supply-chain`, `candidate-promotion` | Task 'task-security-review' requires [auth-review, authorization-review, secrets-scan, injection-review]. Reference profile 'security-reviewer' with model class 'reasoning-strong'. Selected Skills: [security-review, dependency-supply-chain, candidate-promotion]. |
| `task-documentation` | `documentation-agent` | fast-iter | `pull-request-preparation`, `autonomy-budget`, `dependency-supply-chain` | Task 'task-documentation' requires [project-memory-update, progress-tracking, completion-reporting]. Reference profile 'documentation-agent' with model class 'fast-iter'. Selected Skills: [pull-request-preparation, autonomy-budget, dependency-supply-chain]. |

Machine artifact: `.agent/plans/btc15-clock-resilience/manifests.json`

## Evaluation Strategy

After implementation (post-approval), Captain Compass will determine success by:

- Matching task acceptance criteria from the task graph
- Applicable validation layers from `TESTING.md` / evidence matrix
- Security and accessibility reviews when manifests include those tasks
- Adversarial review before merge when scope is non-trivial
- Comparison of outcome vs inferred required capabilities

Capability planning quality for this plan is evaluated by:

- Explicit capability gaps (must not be silent)
- Deterministic Skill ranking reproducibility
- Inspectable agent manifest rationale per task

## Learning Plan

Retain under `.agent/plans/btc15-clock-resilience/`:

- .agent/plans/btc15-clock-resilience/resolve.json
- .agent/plans/btc15-clock-resilience/task-graph.json
- .agent/plans/btc15-clock-resilience/manifests.json
- Link to issue, branch, PR, tests, and evaluation evidence after execution

Use execution evidence in Milestone 2+ to tune Skill confidence and routing.

## Approval Boundary

**Implementation must not begin until the Captain explicitly approves this plan.**

Machine-generated capability matches and agent manifests are **proposals** only. The Captain may approve, revise, or reject before any product implementation proceeds.
