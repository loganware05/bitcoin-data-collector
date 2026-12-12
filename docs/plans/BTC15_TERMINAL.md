# Integrate BTC / 15 into bitcoin-data-collector

**APPROVED by Captain in chat** · Plan `btc15-terminal` · December 12, 2026

## What you will get

Run one local terminal command from the collector repo after setup. The existing BTC / 15 interface opens in Connected mode against the running KXBTC15M monitor. It shows the current market, settlement reference, target, countdown, quotes, model probabilities, net edge, paper recommendation and reason. A chart shows the actual sampled settlement reference across the window. Demo and file Replay remain available without credentials.

All modes stay paper-only. No orders, broker credentials, new feeds, paid services, deployment, strategy changes, schedule changes or changes to either paper clock.

## Repository boundary

- **Destination** [bitcoin-data-collector](https://github.com/loganware05/bitcoin-data-collector/tree/a9ce830ddb12d4d8a58c9ddae3254d4110d5ec18) on `cursor/kalshi-live-decision-system` at `a9ce830`. Recheck the base after approval. The previous approved plan closed with PR #40. PR #42 merged #41 covering separate depth research. Do not merge that branch or disturb its worktree.
- **Source** [BTC-15](https://github.com/loganware05/BTC-15/tree/5163bf8aeeb60a3930f8536a1664fb0e2db91c19) on `main` at `5163bf8`. Import the app under `terminal/` in a dedicated commit with full source SHA and attribution. Use a self-contained snapshot so a normal checkout works without a second repository. Preserve the original GitHub repo and its history. Exclude secrets, generated outputs and the AI Studio prompt under public assets.
- The local collector checkout on `feature/19-agensi-promo-hygiene` has unrelated edits, including its root plan. Keep this proposal in the collector's existing per-plan directory. After approval, create a terminal issue, record the base, tag `rollback/pre-btc15-terminal`, and create an isolated worktree on `feature/<issue>-btc15-terminal`. Carry the approved plan into that worktree and preserve prior plan history.

## Why a local adapter

The Python monitor already writes timestamped `kxbtc15m_tick_*.json` files with a `decisions[]` array. A mounted-drive sample and an offline staging sample both contain the terminal's decision fields. The scheduled interval is 15 seconds. BTC-15 already has an Express server, an optional public HTTPS proxy and a React client. The proxy expects one report. Its local-address restrictions should stay in force.

Add a local file reader to Express behind the existing same-origin API. This keeps the terminal usable without hosting a second service, exposing the collector to the network or changing Python. The monitor remains the sole authority for paper decisions.

## Task graph and acceptance criteria

1. **Import and baseline.** Review the pinned source, package scripts and dependencies. Preserve the React design, existing tests, demo scenarios, replay and export formats. Standardize the documented npm workflow with a reproducible lockfile and tested Node version. Verify the imported application before integration. Keep Node dependencies isolated from Python.
2. **Connect the server.** Add an explicit local launch mode with loopback binding, host and origin checks, no shared preview access and no browser-supplied filesystem paths. Support the monitor's `KXBTC15M_OUTPUT_DIR` override or the Verdant and staging roots under `live_outputs/kxbtc15m/`. Keep the existing remote proxy opt-in and separate. Preserve GET-only routing, validation, response limits, redacted errors and existing proxy restrictions.
3. **Read the correct window.** Use a bounded, cached lookup for recent timestamped files. Avoid rescanning the entire drive on each poll. Read only regular files inside the configured directories. Handle partial writes, missing mounts, duplicates and conflicts. Use UTC report times and open ≤ now < close to choose the current KXBTC15M contract. Require explicit paper-only flags on the monitor envelope and report. Reject future, ambiguous, invalid or execution-enabled records. Preserve nulls, source and evidence flags. Never upgrade a proxy observation to verified evidence.
4. **Display the data.** Serve status, latest decision, health and bounded recent history for the current window. Fill the chart immediately from recent valid readings and update as new files arrive. Preserve gaps. Use the existing sampled chart renderer and label the settlement reference separately from spot. Clear old signals on rollover, disconnect or mode change. A stale report beyond the configured threshold (30 seconds by default) must suppress directional calls. Empty and unavailable states must be explicit. Never substitute demo values.
5. **Handle feed differences.** Collector snapshots persist 15-minute spot candles. The app requests one-minute OHLCV and individual trade prints, neither supplied by the monitor. Mark those local feeds unavailable and keep decision health independent. Do not invent candles, volume, trades, levels or performance. Preserve full rendering when real compatible feeds or replay bundles provide them.
6. **Replay and export.** Verify a raw monitor file, support a bounded batch of tick envelopes for a complete window, and retain existing raw decision, bundle, JSONL and export imports. Validate both envelope and report, deduplicate by ticker and timestamp, and show nothing later than the replay clock. Imported evidence stays unverified. Verify Connected window export can round-trip through Replay.
7. **Validate and deliver.** Complete the checks below, update setup and troubleshooting instructions, project context, decisions, testing and progress. Prepare a collector PR with source attribution, screenshots, evidence and rollback. Leave merging the PR and public deployment outside this approval.

## Evaluation strategy

- Run clean npm install from the lockfile, type checks, existing and new Node unit and API integration tests, production build and local production smoke test. Run the collector's Python tests including the KXBTC15M suite. Compare any failures with baseline.
- Exercise the Python-to-UI contract with a deterministic monitor fixture. Compare a read-only local sample with displayed ticker, timestamps, reference, quotes, model, fees, reason and provenance. Prove a new tick updates the UI without refresh. Check rollover, missing/partial files, stale and future data, duplicate roots, drive loss, reconnection, unavailable feeds and no look-ahead. Verify no writes to collector data or paper state.
- Test Demo, Connected, Replay and export in a browser. Capture desktop and narrow-screen evidence. Review keyboard access, focus, status announcements, contrast and non-color cues. Keep raw local reports and sensitive screenshots out of the public repository.
- Review adversarially for local data exposure, path traversal, symlinks, oversized inputs, secret leakage, remote proxy regressions and accidental execution paths. Inspect the final diff, dependency changes and rollback procedure.

## Required and reusable capabilities

NorthStar identified React and TypeScript, Node API validation, Python fixture compatibility, browser testing, accessibility, security, dependency review, GitHub delivery and evidence capture. No capability gaps or external technology candidates were found. The data gaps are listed in step 5. The generated Python ML work item is inapplicable. No training or model evaluation changes are proposed.

**Proposed agent configuration.** The First Mate handles discovery, the interface contract, implementation, validation, review and documentation. Generated role suggestions are advisory. The UI and server share the report contract and both precede end-to-end validation.

**Learning plan.** Retain the planning outputs in this directory and record the tested source revisions, fixture checks, runtime requirements, observed feed gaps, issue and PR in the implementation evidence.

## Autonomy budget and rollback

Proposed limits are six active engineering hours, eight iterations, two failed validation cycles and zero incremental paid data or API purchases. Start `.agent/budgets/btc15-terminal.md` on approval. At any limit stop and write `.agent/evidence/btc15-terminal/BUDGET_STOP_REPORT.md`.

Stop the terminal to disconnect. The collector continues independently. Before merge the feature branch can be set aside. After merge revert the integration PR against the recorded baseline. No data migration, scheduler rollback or credential rotation is required by this design.

## Approval boundary

The Captain must explicitly approve this plan before implementation. This approval covers the local paper-only integration and PR described above.

Approved on December 12, 2026 for #43. Updated baseline after PR #42 is 75fe9193ea7bc11e4fcb330f516288abee17f1da.
