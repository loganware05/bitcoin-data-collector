# Project Context

## Product

Bitcoin / Kalshi data collector and hourly event scanner: maps BTC price markets, scores fair value, and emits BUY YES / BUY NO / NO TRADE recommendations. Also includes a dedicated **KXBTC15M** 15-minute decision engine (paper-only; live denied).

## KXBTC15M input integrity

ADR-015 and issue #53 define the version-one decision inputs. `kxbtc15m_quotes.py` validates one quote snapshot. `kxbtc15m_index_provider.py` verifies current BRTI observations. `kxbtc15m_evidence.py` checks persisted observations for readiness and Phase B. The running observer and original study artifacts are independent. A generic market update time cannot establish quote freshness. No activation or new collection has been approved.

## Paper terminal

`terminal/` contains the BTC / 15 React app and Express server. Local Connected mode is an opt-in, loopback-only reader of the existing KXBTC15M monitor files. Run `npm --prefix terminal run collector` after `npm --prefix terminal ci`. The server also reads public Coinbase and Kalshi data for display when the active contract is known. Set `BTC15_OFFLINE=1` to disable external reads. Replay reads matched historical depth sidecars on demand. While online, the local server tracks simulated fills and finalized settlements in a private SQLite ledger. Set `BTC15_PAPER_TRACKER=0` to pause. The Python monitor, schedules, daily strategies and both paper clocks remain independent. See [terminal documentation](terminal/README.md).

Connected **Paper results → Forward experiment** reads a separate seven-day, three-strategy observer's published summary and positions on loopback. Selection and privacy controls are documented in [the terminal guide](terminal/README.md#forward-experiment). The experiment does not write to the terminal ledger or alter the monitor.

## Primary data root

`/Volumes/Verdant_AI/btc_kalshi/` (snapshots, models, hourly_outputs, datasets, logs).

**Laptop offline staging:** `~/.local/share/verdant-btc-kalshi/` — hourly scans **and snapshots** write here when the drive is unplugged (if model cache was previously pulled); `sync_verdant_staging.sh` pushes to Verdant on reconnect (ADR-003/005).

## Key hourly path

- `hourly_event_scanner.py` → `hourly_probability_model.py` → `hourly_fair_value_engine.py`
- Fair-value defaults: `min_edge=0.10`, `min_confidence=0.65`, `max_spread=0.08`, `min_liquidity_score=0.50`
- Paper trial (Phase 1, reversible): `hourly_scan.sh` uses `--min-confidence 0.48` via `PAPER_MIN_CONFIDENCE`
- Confidence formula soft-lands mapping: `0.85 + 0.15 * mapping_confidence` (ADR-001)
- BUY YES guards (ADR-002): max model YES 0.85; max OTM strike distance 2%
- BUY NO guards (ADR-002/005): YES OTM ∈ [0.5%, 2%]; never ITM; no model-NO cap
- Settlement eval/fit split + cache (ADR-004); postfix replay Sep13–Oct2 eval-only (ADR-005)

## Workflow

NorthStar (Captain's Compass) installed. Human user is Captain; coordinating agent is First Mate. Product behavior changes require APPROVED `IMPLEMENTATION_PLAN.md`.

## Active workstream

Plan `kxbtc15m-real-market-validation` (#27) — honest settlement-index provenance,
forecast confidence, live label floors. Live money DENIED. Standing next steps
(hourly 30d, Sellbird, Compass experiment.json) preserved in PROGRESS. Evidence:
`.agent/evidence/kxbtc15m-real-market-validation/`.

## Branch note

Default GitHub branch `cursor/kalshi-live-decision-system` carries NorthStar
harness + Kalshi hourly scanner. Live execution authority remains DENIED until
Captain written approval after readiness gates pass.

### BTC15 research boundary
Issue #55 adds a standalone archive and replay CLI. No browser, live observer, decision, execution, ledger or clock integration. The schema and rollout boundary are documented in [.agent/evidence/btc15-capture-replay](.agent/evidence/btc15-capture-replay/README.md).

### BTC15 observation features
The standalone kxbtc15m_indicators.py reads a stopped v1 journal. The feature schema is btc15-indicators-v1. Keep the active observer, tracker, clocks, browser and execution independent of it.

### BTC15 context
kxbtc15m_context.py adds context_v1 to an offline PR 3 report. Supplemental evidence is private, operator-supplied and tied to a journal run, contract and cutoff. No live integration.

### Signal Research panel
The collector advertises /research only with BTC15_RESEARCH=1. The local export path stays server-side. Demo uses synthetic history. Replay uses its own optional research attachment. Paper tracking and Forward experiment remain independent.

### BTC / 15 locked comparison
kxbtc15m_validation.py and kxbtc15m_paper_eval.py operate on stopped journals and receipt-timestamped finalized labels. They cannot place orders, write the paper ledger or advance the observer. Existing study, execution readiness and Phase A checks remain independent.
