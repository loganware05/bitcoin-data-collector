# BTC15 settlement label integrity

**APPROVED by Captain 2026-12-16 Central** · NorthStar · btc15-label-integrity · December 16, 2026 Central

## Decision requested

Approve three reviewable code changes and offline validation for [issue #31](https://github.com/loganware05/bitcoin-data-collector/issues/31). Proposed interpretation of the existing 50-label floor is **50 distinct finalized contracts with verified pre-close decisions**. Retain at least 14 distinct verified UTC decision days. Report legacy counts in parallel. This would change the unit of measurement. Implementation approval permits building and testing the new report in isolation. Activating it as a gate or replacing any production job requires a separate decision.

Keep the active seven-day paper comparison, tracker, deployed dashboard, trading permissions, clocks and retired trial #65 untouched. No live API calls, bulk backfill, file moves, service changes, model training or new trial. No changes to the clock plan. Start from the latest merged default branch after checking drift from f2a09e0. The deployed labels checkout was 0dcd63f at diagnosis. Do not edit it in place.

## Why the current result cannot be relied on

The December 17 UTC local NorthStar diagnosis reproduced 564 matched ticks across 33 contracts and 43 across 18 using overlapping 1,000-market windows. The earlier count is a reconstruction. The harvester replaces previous output, counts repeated observations, and substitutes unjoined labels if the join is empty. Neither reconstructed window establishes 50 independent outcomes.

The external export last succeeded December 2. A zero-byte 19:53:49 UTC tick from that day reproduces the parse failure. Other damaged files may exist. Local fallback can overwrite the shared report. The installed validator credited 21 days while the merged validator found zero on the same 3,109 local decisions. Historical records lacking the required quote and identity fields remain unverified. Fresh decisions may be needed even after a successful repair.

## PR 1 · Restore ingestion and surface gaps

- After approval open a linked follow-up issue, create a rollback tag and separate branch/worktree, start the budget ledger and record baseline revisions. Use a new isolated worktree and checkpoint for each subsequent change. Keep evidence local and redact source identifiers and paths in public summaries.
- Introduce one shared tick reader for kxbtc15m_settlement_labels.py and scripts/execution-gate/kxbtc15m_validation_status.py. Preserve strict fixture behavior. In the operational reader accept bounded regular files below configured roots only. Detect empty, malformed, partial, oversized, unreadable, symlinked, wrong-series and invalid-schema inputs. Check stable metadata before and after reading. Retry changing files on the next scan.
- Quarantine logically with root alias, relative identifier, size, digest where readable, observed time and reason. Never delete, rename or rewrite source data. Record unresolved files and gaps in the coverage denominator. A later valid replacement supersedes the rejection in a new generation while retaining the audit trail.
- Inventory local and external roots independently. Track which were expected, mounted, scanned or missing. Do not create directories on an unmounted volume. Root failure, permission failure or an incomplete scan must produce visible degraded status. A successful local scan cannot erase external history or impersonate a complete combined scan.
- Prove a synthetic zero-byte tick between two valid ticks yields two ingested ticks and one rejection. Exercise invalid UTF-8, broken JSON, wrong payload shape, interrupted writes, mount loss, permissions, and repaired files. Verify unchanged input hashes, no symlink traversal and idempotent rescans.

## PR 2 · Preserve settlements and reconcile contracts

- Inspect settlement_label_store.py for reuse only if its keys and record history support this series. Use an isolated owner-only local SQLite store, separate from all existing journals and tracker databases. Store immutable source versions, decisions, finalized market facts, match records, rejection history and generation metadata. Allow one writer. Stage and validate each generation before transactional publication.
- In kxbtc15m_live_labels.py and the Kalshi client adapter distinguish request failures, partial pages, repeated cursors, page limits, empty results and exhausted history. Retain older finalized outcomes when the current page window moves. Record fetch coverage and unresolved intervals. No implicit historical reconstruction. Import prior exports into staging only, mark missing provenance explicitly, and retain original artifacts.
- Match series and exact contract ticker, close time and strike. Check final status and authoritative YES/NO result, finite settlement fields and consistency with the contract rule. Record actual first receipt separately from exchange finalization. Follow kxbtc15m_validation.py label deadlines. Never infer historical availability from a later fetch. Unknown finalization or conflicting facts remain pending or excluded. Preserve revisions for audit and point-in-time replay.
- Retain separate counts for raw fetched markets, distinct finalized contracts, unmatched outcomes, decision ticks, verified observations, unique matched contracts, conflicts and exclusions. Collapse repeated observation IDs and overlapping roots using kxbtc15m_evidence.py. Quarantine conflicting identities across roots. A contract contributes at most once regardless of tick count. Keep all ticks for diagnostics. Zero matches means zero eligible labels.
- Test rolling pages, repeat scans, corrections, duplicate roots, ticker/strike/close conflicts, late receipts, missing outcomes, duplicate IDs and crash recovery. Reproduce 564/33 and 43/18 with synthetic data. Assert retention of prior facts and exact union by contract. Test a failed refresh retains the last complete generation with visible stale status. Benchmark incremental scans against the 15-minute schedule using a representative fixture.

## PR 3 · Verified readiness and safe publication

- Trace scripts/verdant/kxbtc15m_monitor.sh and kxbtc15m_labels.sh through their effective checkout, configured roots and output schema. The merged monitor already uses atomic_json. Test its output end to end with synthetic market and index inputs through the new reader, join and report. Verify envelope_valid, unique_verified, observation identity, quotes, timestamps, availability and eligibility. Never synthesize IDs or promote source-name-only records. Record producer and validator revisions.
- Publish versioned per-root and combined reports with generation ID, UTC cutoff, scan and harvest completion, last successful refresh, freshness, rejected counts, missing ranges and explicit reasons for ineligibility. Use immutable artifacts and an atomic manifest pointer. Validate the entire generation before advancing it. Keep old reports and the existing gate unchanged during comparison. Readers must detect stale or mixed generations even if the writer crashes.
- Proposed readiness requires both 14 verified UTC days and 50 distinct matched contracts from the same declared evidence interval. Count days from verified decisions only. Count contracts only after verified pre-close evidence and consistent finalized outcomes available by the cutoff. Report matched days separately. Block readiness for incomplete required roots, unknown coverage, unresolved integrity failures or stale refreshes. Propose a freshness limit of two scheduled refresh intervals (30 minutes), subject to Captain review before activation. Show why blocked and preserve all denominators. Keep execution denied.
- Test 13/50, 14/49 and 14/50 boundaries, hundreds of ticks for one contract, zero joins, source-only legacy evidence, unknown availability, stale fallback and failed publication. Require the same result after two offline replays at a frozen cutoff, excluding operational timestamps. A legitimately negative readiness verdict can be a successful implementation.

## Validation, handoff and rollback

1. Use temporary directories and synthetic fixtures first. Run tests/test_kxbtc15m_verified_index_labels.py, tests/test_btc15_validation.py, new reader/store/integration tests and the full Python suite. Run repository static checks, shell syntax checks and offline wrapper smoke tests. Review privacy, leakage across cutoffs, storage permissions and rollback. No UI changes.
2. NorthStar records tests, source revisions, redacted reconciliation counts, schema compatibility, runtime, and adversarial findings for each PR. Require review before merge. If authorized separately, audit read-only copies of both roots at a common cutoff, reconcile every excluded record, compare installed and proposed reports, and document residual coverage gaps. No readiness claim from fixtures.
3. Deliver an operator runbook covering pinned rollout, fallback handling, snapshot hashes, restore rehearsal and post-deployment checks. Schedule no cutover during the active experiment. At a separately approved rollout, verify a newly emitted tick all the way to its final label before relying on the report. If live evidence is insufficient, keep collecting under existing permissions only.
4. Before rollout, revert PRs in reverse order. After a separately approved rollout, stop only the new writer, restore the prior pinned configuration and report pointer, retain the new database and audit trail, and keep readiness blocked on invalid evidence. Never restore an old positive flag as proof.

## Autonomy budget

Across all three changes allow 8 implementation iterations, 2 failed validation cycles, 360 active minutes and no purchases. Track usage in .agent/budgets/btc15-label-integrity.md after approval. Stop at the first limit and file a NorthStar Budget Stop Report. Generated suggestions below are advisory. No additional agents or expanded permissions are authorized.

## Required Capabilities

Inferred from the objective and repository context.

- python-service-development
- ml-training
- ml-evaluation
- experiment-reproducibility
- auth-review
- authorization-review
- secrets-scan
- injection-review
- supply-chain-approval-gate
- unit-test-execution
- integration-test-execution
- definition-of-done-validation
- validation-evidence-capture
- github-issue-create
- github-pr-create
- pr-description-assembly


**Domains detected:** python, security, test, github

**Security-sensitive:** yes

## Reusable Capabilities Found

Approved Compass Skills ranked for this objective (deterministic matcher).

| Skill | Score | Notes |
|---|---:|---|
| `security-review` | 0.5125 | lifecycle_stage=0.15 |
| `dependency-supply-chain` | 0.4281 | lifecycle_stage=0.15 |
| `python-ml` | 0.4125 | lifecycle_stage=0.15 |
| `testing-validation` | 0.4125 | lifecycle_stage=0.15 |
| `github-integration` | 0.3563 | lifecycle_stage=0.15 |
| `pull-request-preparation` | 0.3281 | lifecycle_stage=0.15 |
| `accessibility-review` | 0.3 | lifecycle_stage=0.15 |
| `autonomy-budget` | 0.3 | lifecycle_stage=0.15 |
| `capability-planning` | 0.3 | lifecycle_stage=0.15 |
| `code-structure-cleanup` | 0.3 | lifecycle_stage=0.15 |
| `docker-cloud` | 0.3 | lifecycle_stage=0.15 |
| `harness-gc` | 0.3 | lifecycle_stage=0.15 |
| `implementation-planning` | 0.3 | lifecycle_stage=0.15 |
| `ios-engineering` | 0.3 | lifecycle_stage=0.15 |
| `linear-integration` | 0.3 | lifecycle_stage=0.15 |
| `node-engineering` | 0.3 | lifecycle_stage=0.15 |
| `notion-integration` | 0.3 | lifecycle_stage=0.15 |
| `playwright-browser-validation` | 0.3 | lifecycle_stage=0.15 |
| `postgres-prisma` | 0.3 | lifecycle_stage=0.15 |
| `project-overseer` | 0.3 | lifecycle_stage=0.15 |
| `react-engineering` | 0.3 | lifecycle_stage=0.15 |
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
| `know-adr-004` | decision | 0.1333 | ADR-004: Local issue/PR fallback when GitHub is unavailable |
| `know-adr-005` | decision | 0.1333 | ADR-005: V0.2 adds GitHub Stage 1, React/Playwright Skills, and first hooks |
| `know-adr-006` | decision | 0.1333 | ADR-006: V0.3 adds Node and Postgres/Prisma Skills |
| `know-adr-014` | decision | 0.1333 | ADR-014: Critical hooks are fail-closed; autonomy budgets are ledger-backed (v1.2.0) |
| `know-adr-016` | decision | 0.1333 | ADR-016: P2 evals, harness GC, sessions, supply-chain, soft-hook skips (v1.4.0) |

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

Execution order: task-discovery → task-architecture → task-impl-ml → task-validation → task-security-review → task-documentation

| Task ID | Objective | Dependencies | Parallelizable |
|---|---|---|---|
| `task-discovery` | Discover repository structure, tooling, risks, and conventions | — | no |
| `task-architecture` | Define components, contracts, data changes, and rollback strategy | task-discovery | no |
| `task-impl-ml` | Implement ML/data pipeline changes with reproducible experiments | task-architecture (hard) | yes |
| `task-validation` | Run applicable validation layers and capture evidence | task-impl-ml (symlink) | no |
| `task-security-review` | Review security-sensitive changes for auth, secrets, and injection risks | task-impl-ml (symlink) | yes |
| `task-documentation` | Update project memory docs and completion records | task-validation, task-security-review | no |

Machine artifact: `.agent/plans/btc15-label-integrity/task-graph.json`

## Proposed Agent Configuration

One manifest per task. Reference profiles map to existing `.cursor/agents/` templates.

| Task | Profile | Model class | Skills | Rationale |
|---|---|---|---|---|
| `task-discovery` | `repository-scout` | reasoning-strong | `repository-discovery`, `capability-planning`, `dependency-supply-chain` | Task 'task-discovery' requires [repo-structure-mapping, tooling-identification, convention-discovery]. Reference profile 'repository-scout' with model class 'reasoning-strong'. Selected Skills: [repository-discovery, capability-planning, dependency-supply-chain]. |
| `task-architecture` | `architecture-agent` | reasoning-strong | `dependency-supply-chain`, `capability-planning`, `code-structure-cleanup` | Task 'task-architecture' requires [component-boundary-design, api-contract-definition, migration-rollback-strategy]. Reference profile 'architecture-agent' with model class 'reasoning-strong'. Selected Skills: [dependency-supply-chain, capability-planning, code-structure-cleanup]. |
| `task-impl-ml` | `implementation-agent` | coding-strong | `python-ml`, `autonomy-budget`, `code-structure-cleanup` | Task 'task-impl-ml' requires [python-service-development, ml-training, ml-evaluation, experiment-reproducibility]. Reference profile 'implementation-agent' with model class 'coding-strong'. Selected Skills: [python-ml, autonomy-budget, code-structure-cleanup]. |
| `task-validation` | `test-engineer` | coding-strong | `testing-validation`, `accessibility-review`, `dependency-supply-chain` | Task 'task-validation' requires [unit-test-execution, integration-test-execution, definition-of-done-validation, validation-evidence-capture]. Reference profile 'test-engineer' with model class 'coding-strong'. Selected Skills: [testing-validation, accessibility-review, dependency-supply-chain]. |
| `task-security-review` | `security-reviewer` | reasoning-strong | `security-review`, `dependency-supply-chain`, `candidate-promotion` | Task 'task-security-review' requires [auth-review, authorization-review, secrets-scan, injection-review]. Reference profile 'security-reviewer' with model class 'reasoning-strong'. Selected Skills: [security-review, dependency-supply-chain, candidate-promotion]. |
| `task-documentation` | `documentation-agent` | fast-iter | `pull-request-preparation`, `autonomy-budget`, `dependency-supply-chain` | Task 'task-documentation' requires [project-memory-update, progress-tracking, completion-reporting]. Reference profile 'documentation-agent' with model class 'fast-iter'. Selected Skills: [pull-request-preparation, autonomy-budget, dependency-supply-chain]. |

Machine artifact: `.agent/plans/btc15-label-integrity/manifests.json`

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

Retain under `.agent/plans/btc15-label-integrity/`:

- .agent/plans/btc15-label-integrity/resolve.json
- .agent/plans/btc15-label-integrity/task-graph.json
- .agent/plans/btc15-label-integrity/manifests.json
- Link to issue, branch, PR, tests, and evaluation evidence after execution

Use execution evidence in Milestone 2+ to tune Skill confidence and routing.

## Approval Boundary

**Implementation must not begin until the Captain explicitly approves this plan.**

Machine-generated capability matches and agent manifests are **proposals** only. The Captain may approve, revise, or reject before any product implementation proceeds.
