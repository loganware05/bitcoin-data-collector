# Deployment Proposal — BTC15 Verdant Pipeline Stage 1 (#80)

- **Status:** PROPOSAL ONLY — **requires separate Captain authorization before any LaunchAgent change**
- **Baseline deployed checkout:** `/Users/loganware/bitcoin-data-collector-kxbtc15m` @ `0dcd63ff46eabe4c7fce853c31fe499cce9ea843` (PR #36, 2026-11-16)
- **Target code base:** `origin/cursor/kalshi-live-decision-system` (`c476e69`) + Stage 1 PR (`#80`)
- **Live execution authority:** **DENIED** (`approved_for_execution: false`, no live-order helpers in release manifest)
- **Full SHA-256 inventory:** `.agent/evidence/btc15-verdant-pipeline/stage1-inventory.json`

## Affected Job Labels (do NOT switch all tasks at once)

| LaunchAgent Label | Current Action | Proposed Stage 1 Rollout |
|---|---|---|
| `com.verdant.btc-kalshi.kxbtc15m-monitor` | Runs `0dcd63f` every ~20s into flat exFAT dir | **Phase 1A (authorized separately):** point to pinned release `current` symlink (read-only `0o444`/`0o555`) |
| `com.verdant.btc-kalshi.kxbtc15m-labels` | Crashes (exit `1`) on empty tick files (`JSONDecodeError`) | **Parallel offline shadow check only** via `btc15_release.py shadow-check`; do not replace production writer in Stage 1 |
| `com.verdant.btc-kalshi.weekly-retrain` | Crashes (exit `1`) at `weekly_retrain.sh:44` (`SINCE_ARGS[@]: unbound variable`) | Deploy `weekly_retrain.sh` guarded expansion fix separately when authorized |
| `com.verdant.btc-kalshi.execution-gate-paper-tick` | Active (day 44 on `paper_buy_no_v1`) | **UNTOUCHED** |
| `com.verdant.btc-kalshi.kxbtc15m-paper-tick` | Active (day 44 on `paper_kxbtc15m_v1`; non-fatal label warning) | **UNTOUCHED** |
| `com.verdant.btc-kalshi.hourly-scan` | Active (stderr log 208 MB) | **UNTOUCHED** |
| `com.verdant.btc-kalshi.snapshot-daemon` | Active | **UNTOUCHED** |
| `com.verdant.btc-kalshi.sync-staging` | Active | **UNTOUCHED** |

## Release Build & Verification (Before Any Cutover)

```bash
python3 scripts/verdant/btc15_release.py build \
  --dest-root "${HOME}/.local/share/verdant-btc-kalshi/releases" \
  --release-id "stage1-<git-sha>"
python3 scripts/verdant/btc15_release.py verify \
  --release-dir "${HOME}/.local/share/verdant-btc-kalshi/releases/stage1-<git-sha>"
python3 scripts/verdant/btc15_release.py smoke
```

## Health Probes

1. `btc15_release.py verify --release-dir <current>` returns `ok: true` with `approved_for_execution: false` and `live_orders: "DENIED"`.
2. Latest tick contains `trace.schema == "btc15.decision.trace.v1"`, `trace.pre_filter_captured == true`, monotonically increasing `trace.sequence`, and non-empty `trace.producer_revision`.
3. No empty (`0`-byte) tick files produced (enforced by `atomic_json` temp+fsync+replace).
4. Both paper clocks (`paper_buy_no_v1`, `paper_kxbtc15m_v1`) remain untouched with zero gap resets.
5. `kxbtc15m_label_shadow.py` offline check reports `would_meet_floors: false` for legacy unverified rows.

## Stop Conditions

Immediately halt rollout and roll back if any of the following occurs:

- `verify` reports a hash mismatch, unexpected file, symlink, or forbidden order token.
- Monitor emits 3 consecutive ticks without `trace.schema` or stalls for > 120 seconds.
- Any `0`-byte or corrupt tick file is written by the pinned release.
- Paper clock `day_clock.json` changes unexpectedly or resets.
- `approved_for_execution` is anything other than `false`.

## Rollback Procedure

1. Repoint only the affected job (`com.verdant.btc-kalshi.kxbtc15m-monitor`) back to `/Users/loganware/bitcoin-data-collector-kxbtc15m` (`0dcd63f`) **or** run:
   ```bash
   python3 scripts/verdant/btc15_release.py rollback \
     --dest-root "${HOME}/.local/share/verdant-btc-kalshi/releases" \
     --target "<previous-verified-release-id>"
   ```
2. Reload only that LaunchAgent (`launchctl kickstart -k` / `bootout`+`bootstrap` for that plist alone).
3. Preserve all previous release generations and tick files (never delete automatically).
4. Verify dashboard, paper tracker, and monitor continuity before resuming.
5. Code rollback: revert PR for issue `#80` (rollback tag: `rollback/pre-btc15-verdant-stage1` @ `c476e69`).
