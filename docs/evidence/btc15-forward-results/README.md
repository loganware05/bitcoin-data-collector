# BTC / 15 forward experiment review

December 13, 2026 · [Issue #51](https://github.com/loganware05/bitcoin-data-collector/issues/51) · Base a91cbda

[Desktop fixture](forward-1440.png) · [Phone fixture](forward-390.png) · [Operator guide](../../../terminal/README.md#forward-experiment) · [Test instructions](../../../TESTING.md#btc--15-forward-experiment)

Both screenshots use temporary synthetic records. The numbers demonstrate formatting, simultaneous signals, a missed cap and independent series. They provide no evidence of strategy performance.

## Validation

- Clean install, TypeScript, production build and npm audit passed. Both normal and offline terminal profiles passed all 44 tests. All 123 Python tests passed. Node emitted its experimental SQLite warning and the existing pytz deprecation warning appeared during pytest.
- Chromium exercised both browser profiles. Checks included empty results, recovery after a mixed publication, three strategy cards, position filtering, the settlement table, pagination, tracker switching, Replay, Demo and the offline boundary. Inspected 1440, 390 and 320 px layouts. [Accessibility details](../../../.agent/evidence/accessibility/btc15-forward-results.md)
- A separate production instance with no market reports and its tracker disabled read the real observer's exports. An initial cold-load check found the shortcut scrolled before data arrived. Delaying the jump until the first response fixed it. A fresh-document regression check verifies focus and viewport placement.
- After verifying the previous process, replaced only the loopback terminal. Confirmed one listener, the same private ledger and existing positions, recent tracker checks, a healthy monitor and the original independent observer process. All three summaries and every available attempt matched the private exports. The read-only comparison included an actual paper settlement. No local data, paths or real-run screenshots are included.

## Adversarial review

The route rejects cross-origin access, writes, query parameters, invalid market identities, unsafe links, ambiguous discovery, excess size, invalid arithmetic and mismatched publications. Misaligned exports leave the last validated view visibly dated. A missed cap may share the market outcome but never contributes a close. The server requires a trusted local environment. No extra package, network source, database write path or scheduled task was added. [Security details](../../../.agent/evidence/security/btc15-forward-results.md)

## Rollback

Stop only the local terminal and restart with `BTC15_EXPERIMENT_DIR=0 npm --prefix terminal run collector` to hide the experiment while keeping the tracker. For full rollback, start the previous terminal at commit `a91cbda` (local checkpoint `rollback/pre-btc15-forward-results`) or revert the PR after merge. Confirm one listener, a fresh tracker check and no experiment route. Keep the private observer, files, ledger, daily jobs and schedules intact. There is no migration.
