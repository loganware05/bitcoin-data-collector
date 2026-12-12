# BTC / 15 market feeds

**APPROVED in advance by the Captain in chat** · December 12, 2026 · `btc15-market-feeds`

## Scope and acceptance

Add actual one-minute BTC-USD spot candles, a trade tape and visual order-book depth to the connected local terminal from #44. Default base `cursor/kalshi-live-decision-system` at `45d0cf33fe35098996f81b5ff880a9c379e1cdec`. Create an issue, local rollback tag and isolated feature worktree. Prior approval covers implementation and a PR. Keep execution denied. No deployment, paid data, credentials, scheduled collection, new trial, strategy or paper-clock changes.

1. Reuse the Express loopback reader. Add a fixed same-origin GET route with cached, size-limited, timed public reads from Coinbase Exchange and Kalshi. Only use the monitor-selected active ticker. Provide an offline switch. Keep monitor polling independent and preserve the remote bridge.
2. Normalize completed one-minute candles with volume, timestamped BTC-USD spot prints and active-contract Kalshi trades. Respect price units, fractional sizes, taker semantics and provenance. Bound trade history, deduplicate and drop future or wrong-market records. Keep the sampled settlement chart available. Preserve export and prevent Replay from showing completed prices before bar close.
3. Render live bid depth on both Kalshi outcomes, with sizes, complementary asks, local receipt age and accessible labels. Show one-sided, empty, stale, crossed and unavailable states honestly. Clear old-market data at rollover. Never infer fills. Show sample limits, provider failures and feed identity. Keep Demo and file Replay isolated.
4. Verify with fixture unit and API tests, browser tests and desktop/phone screenshots, TypeScript, npm audit, clean production build, collector regression suite and a public-data smoke test. Review security, keyboard use, contrast and rollback. Update docs and open the collector PR.

## Capabilities and budget

NorthStar planning covers React, Node, TypeScript, provider validation, browser testing, review and evidence. The First Mate handles the tasks in order. Retain the plan outputs and document the verified provider contracts and known limitations. No new autonomous agents or external tools are required.

Track up to eight iterations, two failed validation cycles and six active hours in `.agent/budgets/btc15-market-feeds.md`. No paid purchases. At any limit stop and record a Budget Stop Report under `.agent/evidence/btc15-market-feeds/`.

## Rollback

Use the offline switch or stop the terminal. Revert the PR to restore #44. The original monitor and data remain unchanged.
