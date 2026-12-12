# BTC / 15 validation for #43

December 12, 2026. Collector base `75fe919` includes PR #42. Source [BTC-15 at 5163bf8](https://github.com/loganware05/BTC-15/tree/5163bf8aeeb60a3930f8536a1664fb0e2db91c19) was imported under `terminal/` without the public prompt. The original repository is unchanged.

## Reproduction and results

Follow [TESTING.md](../../../TESTING.md#btc--15-paper-terminal). Node 22.17 and npm 10.9 installed the locked dependencies successfully. TypeScript, Vite production build and all 19 Node tests passed. npm audit reported zero known vulnerabilities. Python 3.12 passed 123 tests with the same pytz deprecation warning as the baseline.

The browser test used Python-generated fixture decisions and a frozen clock. A stale decision was suppressed. A new file updated the settlement reference without refresh. The test exercised keyboard dismissal of the evidence dialog, download and replay of the window, multiple input files and switching Demo back to Connected. Source files retained their original contents.

- [Desktop fixture at 1440 × 960](connected.png)
- [Mobile fixture at 390 × 844](mobile.png)

Manual review checked the chart, ticker and countdown, text contrast, source and freshness labels, focus visibility, missing feeds and layout at both widths. No external accessibility certification or screen-reader testing was performed.

## Read-only smoke and adversarial review

On loopback, a new UTC window initially returned a waiting state. After reports arrived, 18 fields in the normalized response matched the corresponding mounted tick, including quotes, both net edges, model UP probability, source flags, paper lock and recommendation. Chromium rendered the new market. The smoke test read existing files and left the monitor, clocks and schedules alone. No public deployment was performed.

The local service rejects other Host and Origin values, shared previews, writes, unexpected routes and query parameters. Automated cases include symlinks, a partial file, oversize input, drive loss and recovery, duplicates, conflicting copies, future reports, expiration and unsafe execution flags. Local paths are operator configuration only. Trust the configured input directories and local machine. The cache assumes completed tick files are immutable. Late backfills of old filenames can require restarting the server.

## Rollback

Stop the local server with Ctrl+C. The monitor does not depend on it. Before merge, leave the feature branch unused. After merge, revert the integration PR on a new branch and review the revert against `75fe9193ea7bc11e4fcb330f516288abee17f1da` (local tag `rollback/pre-btc15-terminal`). No database, model, data directory or scheduler changes are involved.
