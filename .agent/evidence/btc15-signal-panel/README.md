# BTC / 15 · Signal Research

NorthStar #61 · December 14, 2026 · Base de38544

[Desktop](desktop.png) · [390 px mobile](mobile.png). Screenshots use synthetic observations and illustrative outcomes. No trading performance is implied.

## Operating boundary

The panel is closed initially. Only a loopback collector started with `BTC15_RESEARCH=1` advertises it. The existing collector startup, offline choices and tracker settings remain under operator control. No service was activated. Set `BTC15_RESEARCH_FILE` server-side to one private JSON file outside the served directory for Connected observations. The browser cannot choose the path. The existing loopback guard applies to GET /api/bridge/research. The route rejects queries and other methods, reads a regular file up to 4 MiB without following its final symlink, and projects selected fields. Do not include secrets. Errors omit paths and payloads.

With the panel expanded, Connected reads the export every five seconds after the last request completes. Requests time out after eight seconds. A failure clears values and triggers a retry. A missing file setting produces an empty result. A file that stops updating ages into a delayed state. Publish complete files by atomic replacement. No automatic publisher or live subscription is installed.

Demo uses only visible synthetic decisions and leaves unavailable research fields empty. Imported Replay accepts a `research` property in a standard decisions bundle or window export. Supply the same object described below. An import without it shows no matching research. The panel never borrows Connected data for Replay. Scrubbing filters samples and comparison availability at every render. Contract identity includes the exact ticker, target, open and close. The chart uses the last available observation and breaks lines across missing values or more than 30 seconds between samples.

## Export contract

The server file and optional replay attachment use the following shape.

```json
{
  "schema": "btc15.research.v1",
  "source": "journal",
  "observations": [],
  "comparisons": []
}
```

Use `synthetic` for examples and `journal` only for reviewed records from a single run. Each observation is one complete [PR 3](../btc15-repricing-distance/README.md) or [PR 4](../btc15-market-context/README.md) CLI result at a distinct cutoff. For example, on a stopped private archive, use the following to construct one local export. Set the source according to the actual inputs.

```sh
python3 kxbtc15m_context.py "$PRIVATE_ARCHIVE" --as-of "$UTC_CUTOFF" |
  jq -s --arg source "$SOURCE" '{schema:"btc15.research.v1", source:$source, observations:., comparisons:[]}'
```

Supply up to 2,000 observations. Mixed runs and ambiguous duplicates are rejected. Use timezone-aware timestamps. Current index and quote timestamps must respect source, receipt and cutoff order, the 30-second age limit and five-second receipt skew for a valid pair. Paired coverage counts usable endpoints among the matching exported rows. It does not establish continuous coverage or a P1 pass. Verification refers to upstream BRTI provenance. Local JSON cannot independently authenticate it.

Comparisons are optional precomputed matched summaries, up to 100 rows. The display neither trains a model nor matches outcomes. Only include summaries known at `available_at` in UTC. Use model IDs A-v1 through D-v1 or later numeric versions, `minutes` bands 0–1, 1–5, 5–10 or 10–15, and `basis` settlement, early exit or pending. Include integer contracts, missing fraction, Brier score, absolute calibration error as a fraction, net after costs and drawdown in USD, and lower and upper paired Brier difference bounds. Field names are `contracts`, `missing`, `brier`, `calibration`, `net`, `drawdown`, `low` and `high`. Pending scores are suppressed. No study results were generated for PR 5.

## Rollback

Unset BTC15_RESEARCH or set it to 0 on the next collector start. The route and panel disappear. Revert the PR if needed. The local checkpoint is rollback/pre-btc15-signal-panel. Preserve private exports, paper state and clocks.

## Validation and review

TypeScript, production build, staged whitespace and dependency audit passed. All 51 terminal tests passed in both normal and offline profiles. All 227 Python tests passed with two existing datetime deprecation warnings. The bundled Chromium process crashed before page load. The installed Chrome executable completed the production browser tests in isolated sessions.

The panel checks exercised keyboard expansion and collapse, 1440 and 390 px layouts, stale exports, lost and restored connections, backward replay scrubbing, future comparison suppression and mode isolation. The two existing browser profiles passed with research disabled, including the temporary tracker and Forward experiment fixtures. No operator ledger, live capture, production deployment or real trading results were used.

NorthStar review btc15-61-final raised six import flags for fixture aliases and MAX_IMPORT_BYTES. Direct runtime imports, TypeScript and the tests confirmed these resolve. Running the security review patterns against the staged diff confirmed the only credential-like assignment was the synthetic browser-test sentinel used to verify response filtering. No credential was present.
