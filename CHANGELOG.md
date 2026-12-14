# Changelog

## Unreleased

### Fixed

- BTC / 15 paper decisions now reconstruct missing asks only from qualifying opposing bids. Unsupported snapshots abstain. A strike, payout or claimed source alone cannot count toward verified research days (#53).

### Added
- BTC / 15 now monitors three forward paper strategies in Connected Paper results, with per-strategy history, coverage and freshness indicators (#51).
- KXBTC15M live settlement label harvester + 15m LaunchAgent (`kxbtc15m-labels`)
- Kalshi RSA/Ed25519 request signing and CF Benchmarks BRTI REST passthrough (soft-fail without creds)
- Index cascade prefers `cf_benchmarks` before spot for edge-eligible paper ticks (#31)

### Notes
- Live money remains DENIED; label floor can accumulate without CF auth; edge days require Kalshi API credentials + CF entitlement

## Unreleased

### Added

- **KXBTC15M real-market validation** (#27 / ADR-009): monitor bash 3.2 hotfix,
  honest index provenance cascade, forecast vs mapping confidence, dual Phase A
  floors, validation status CLI — live money still DENIED
- **KXBTC15M live-readiness pipeline** (paper-only) (#24 / ADR-008): 15s monitor
  LaunchAgent, daily `paper_kxbtc15m_v1` tick @ 23:50, dual-mode edge evidence,
  Phase A fixture harness, dual-track STATUS — live money still DENIED
- Dedicated **KXBTC15M** 15-minute decision engine (paper-only) (#21 / ADR-007):
  series discovery, settlement-aligned probability, 10s monitor, contract-specific
  ML train/eval fixtures, and separate `paper_kxbtc15m_v1` paper tick state dir
- Agensi listing CTA on README + Sellbird promotion pack under `docs/promotion/` (#19)
- XRV Pilot B paper-continuity evidence (`.agent/evidence/xrv-pilot-b-paper-continuity/`) — live execution remains DENIED
- Daily paper-tick LaunchAgent (`com.verdant.btc-kalshi.execution-gate-paper-tick`) via PR #16
- `paper_tick_daily.sh` remote→local staging hourly fallback + `continuity_alert.json` soft-skip
- DayClock unit tests (`tests/test_execution_gate_day_clock.py`)
- Execution-gate evidence tree (`.agent/evidence/execution-gate-evidence/`) for AHF-P06 follow-on — live execution remains DENIED
- Non-execution harnesses: `scripts/execution-gate/phase_a_cpcv_dsr.py`, `phase_b_paper_loop.py`, `phase_c_breaker_stubs.py`
- BUY NO minimum OTM floor `min_buy_no_otm_pct=0.005` (0.5%) — ADR-005 / #9
- Offline Verdant snapshot cache pull/push; offline snapshot daemon when model cache present
- `kalshi_settlement_eval.py --until` and `scripts/verdant/settlement_sep13_oct2_replay.sh`

### Changed

- Paper day clock restarted 2026-11-12 after `calendar_gap_days=26` (day 1/30 under `paper_buy_no_v1`)
- ADR-002 BUY NO band is now 0.5%–2% OTM (was 0%–2% ATM/OTM)
- ADR-003 staging also caches recent snapshots (`BTC_KALSHI_SNAPSHOT_CACHE_DAYS`, default 21)

### Fixed

### 2026-12-14 · #55
Added opt-in KXBTC15M research capture, point-in-time replay and 48-hour P1 coverage reports. No change to active services.

### 2026-12-14 · #57
Added read-only BTC15 gap60 and normalized distance estimates with explicit timing diagnostics and missing-data reasons.

### 2026-12-14 · #59
Added a standalone offline BTC15 market context reader with four optional indicators and per-feature validity reasons.

### 2026-12-14 · #61
Added the optional BTC / 15 Signal Research panel, aligned charts, point-in-time replay and outcome comparison display.

### 2026-12-14 · #63
Added offline BTC15 preregistration, matched forecast scoring, day-block uncertainty, separate paper scenarios and synthetic evidence.
