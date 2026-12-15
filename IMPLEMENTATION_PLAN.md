# BTC15 dashboard • 3–8 minutes left
Approved by Captain on 2026-12-14 (#66) | btc15-timed-toggle | Base 190d3e2 | Separate from trial #65

## Scope and acceptance
The experiment already reports timed attempts. Add an off-by-default keyboard-accessible “3–8 minutes left” switch in Paper decision. Off preserves the existing decision. On shows the first validated timed signal for the displayed current contract, with YES or NO, signal time, time remaining, signal ask and separate simulation status. Keep the recorded signal identifiable as history after its window. Clear it at rollover. Distinguish waiting, watching without a signal, window closed and stale/unavailable. Do not substitute the default side or count a missed fill as a trade.

Use the existing read-only forward experiment feed and its refresh cycle. The observer takes the first qualifying tick with 180–480 seconds inclusive remaining, index strictly above (YES) or below (NO) strike by at most $20 and moving in that direction versus the latest sample 30–55 seconds earlier. No second strategy engine. Reject mismatched market, stale, stopped or absent data. Never show connected signals in demo or replay. Availability depends on the existing forward observer and its fixed horizon.

## Execution and safeguards
After approval create a separate issue, rollback tag, feature branch and isolated worktree from the merged base. Inspect terminal App, DecisionRail, experiment state and validation. Implement a pure display selector, accessible controls, responsive styling and tests. Update terminal documentation and NorthStar evidence. No new dependencies, credentials, orders, writes to feeds, deployment, process restarts, experiment changes or changes to trial #65. No delegation.

## Validation and rollback
Test default parity, both sides, exact boundaries and adjacent times, absent/stale inputs, missed fills, rollover and mode isolation. Run terminal lint, typecheck/build, unit/integration and offline tests. Capture isolated browser desktop/mobile screenshots and check keyboard, labels, focus and contrast. Review privacy, trading isolation and staged diff adversarially before PR. Roll back by reverting the feature commit. No data migration.

## Autonomy budget
8 iterations, 2 failed validation cycles, 360 active minutes, no purchases. Track an execution ledger and stop at limits. Generated capability suggestions below are advisory and do not authorize additional agents or expanded scope.

## Required Capabilities

Inferred from the objective and repository context.

- react-component-development
- typescript-ui
- component-testing
- keyboard-navigation-review
- playwright-execution
- e2e-testing
- ui-evidence-capture
- auth-review
- authorization-review
- secrets-scan
- injection-review
- supply-chain-approval-gate
- unit-test-execution
- integration-test-execution
- definition-of-done-validation
- validation-evidence-capture


**Domains detected:** react, playwright, security, test

**Security-sensitive:** yes

## Reusable Capabilities Found

Approved Compass Skills ranked for this objective (deterministic matcher).

| Skill | Score | Notes |
|---|---:|---|
| `security-review` | 0.5125 | lifecycle_stage=0.15 |
| `dependency-supply-chain` | 0.4281 | lifecycle_stage=0.15 |
| `testing-validation` | 0.4125 | lifecycle_stage=0.15 |
| `playwright-browser-validation` | 0.3844 | lifecycle_stage=0.15 |
| `react-engineering` | 0.3844 | lifecycle_stage=0.15 |
| `accessibility-review` | 0.3281 | lifecycle_stage=0.15 |
| `autonomy-budget` | 0.3 | lifecycle_stage=0.15 |
| `capability-planning` | 0.3 | lifecycle_stage=0.15 |
| `code-structure-cleanup` | 0.3 | lifecycle_stage=0.15 |
| `docker-cloud` | 0.3 | lifecycle_stage=0.15 |
| `github-integration` | 0.3 | lifecycle_stage=0.15 |
| `harness-gc` | 0.3 | lifecycle_stage=0.15 |
| `implementation-planning` | 0.3 | lifecycle_stage=0.15 |
| `ios-engineering` | 0.3 | lifecycle_stage=0.15 |
| `linear-integration` | 0.3 | lifecycle_stage=0.15 |
| `node-engineering` | 0.3 | lifecycle_stage=0.15 |
| `notion-integration` | 0.3 | lifecycle_stage=0.15 |
| `postgres-prisma` | 0.3 | lifecycle_stage=0.15 |
| `project-overseer` | 0.3 | lifecycle_stage=0.15 |
| `pull-request-preparation` | 0.3 | lifecycle_stage=0.15 |
| `python-ml` | 0.3 | lifecycle_stage=0.15 |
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
| `know-adr-005` | decision | 0.3636 | ADR-005: V0.2 adds GitHub Stage 1, React/Playwright Skills, and first hooks |
| `know-adr-015` | decision | 0.2727 | ADR-015: P1 phase commands, evidence matrix, multi-runtime pointers (v1.3.0) |
| `know-exp-exp-fixture-contact-counter` | performance | 0.2727 | Experience exp-fixture-contact-counter (success) |
| `know-adr-004` | decision | 0.1818 | ADR-004: Local issue/PR fallback when GitHub is unavailable |
| `know-adr-006` | decision | 0.1818 | ADR-006: V0.3 adds Node and Postgres/Prisma Skills |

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

Execution order: task-discovery → task-architecture → task-impl-frontend → task-validation → task-security-review → task-documentation

| Task ID | Objective | Dependencies | Parallelizable |
|---|---|---|---|
| `task-discovery` | Discover repository structure, tooling, risks, and conventions | — | no |
| `task-architecture` | Define components, contracts, data changes, and rollback strategy | task-discovery | no |
| `task-impl-frontend` | Implement frontend/UI changes for the approved scope | task-architecture (hard) | yes |
| `task-validation` | Run applicable validation layers and capture evidence | task-impl-frontend (symlink) | no |
| `task-security-review` | Review security-sensitive changes for auth, secrets, and injection risks | task-impl-frontend (symlink) | yes |
| `task-documentation` | Update project memory docs and completion records | task-validation, task-security-review | no |

Machine artifact: `.agent/plans/btc15-timed-toggle/task-graph.json`

## Proposed Agent Configuration

One manifest per task. Reference profiles map to existing `.cursor/agents/` templates.

| Task | Profile | Model class | Skills | Rationale |
|---|---|---|---|---|
| `task-discovery` | `repository-scout` | reasoning-strong | `repository-discovery`, `capability-planning`, `dependency-supply-chain` | Task 'task-discovery' requires [repo-structure-mapping, tooling-identification, convention-discovery]. Reference profile 'repository-scout' with model class 'reasoning-strong'. Selected Skills: [repository-discovery, capability-planning, dependency-supply-chain]. |
| `task-architecture` | `architecture-agent` | reasoning-strong | `dependency-supply-chain`, `capability-planning`, `code-structure-cleanup` | Task 'task-architecture' requires [component-boundary-design, api-contract-definition, migration-rollback-strategy]. Reference profile 'architecture-agent' with model class 'reasoning-strong'. Selected Skills: [dependency-supply-chain, capability-planning, code-structure-cleanup]. |
| `task-impl-frontend` | `implementation-agent` | coding-strong | `react-engineering`, `autonomy-budget`, `code-structure-cleanup` | Task 'task-impl-frontend' requires [react-component-development, typescript-ui, component-testing]. Reference profile 'implementation-agent' with model class 'coding-strong'. Selected Skills: [react-engineering, autonomy-budget, code-structure-cleanup]. |
| `task-validation` | `test-engineer` | coding-strong | `testing-validation`, `playwright-browser-validation`, `accessibility-review` | Task 'task-validation' requires [unit-test-execution, integration-test-execution, definition-of-done-validation, validation-evidence-capture, playwright-execution, e2e-testing, ui-evidence-capture]. Reference profile 'test-engineer' with model class 'coding-strong'. Selected Skills: [testing-validation, playwright-browser-validation, accessibility-review]. |
| `task-security-review` | `security-reviewer` | reasoning-strong | `security-review`, `dependency-supply-chain`, `candidate-promotion` | Task 'task-security-review' requires [auth-review, authorization-review, secrets-scan, injection-review]. Reference profile 'security-reviewer' with model class 'reasoning-strong'. Selected Skills: [security-review, dependency-supply-chain, candidate-promotion]. |
| `task-documentation` | `documentation-agent` | fast-iter | `pull-request-preparation`, `autonomy-budget`, `dependency-supply-chain` | Task 'task-documentation' requires [project-memory-update, progress-tracking, completion-reporting]. Reference profile 'documentation-agent' with model class 'fast-iter'. Selected Skills: [pull-request-preparation, autonomy-budget, dependency-supply-chain]. |

Machine artifact: `.agent/plans/btc15-timed-toggle/manifests.json`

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

Retain under `.agent/plans/btc15-timed-toggle/`:

- .agent/plans/btc15-timed-toggle/resolve.json
- .agent/plans/btc15-timed-toggle/task-graph.json
- .agent/plans/btc15-timed-toggle/manifests.json
- Link to issue, branch, PR, tests, and evaluation evidence after execution

Use execution evidence in Milestone 2+ to tune Skill confidence and routing.

## Approval Boundary

**Implementation must not begin until the Captain explicitly approves this plan.**

Machine-generated capability matches and agent manifests are **proposals** only. The Captain may approve, revise, or reject before any product implementation proceeds.
