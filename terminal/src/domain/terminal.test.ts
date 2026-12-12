import test from 'node:test';
import assert from 'node:assert/strict';
import {
  DEFAULT_SETTINGS,
  computeTimeRemainingSeconds,
  evaluateFeedHealth,
} from './clock';
import {
  buildContractDecisionHistory,
  computeSameSideMidpoint,
  evaluateDecisionReport,
} from './decision';
import {
  UNAVAILABLE,
  formatCountdownMmSs,
  formatEdgeCents,
  formatPercentagePoints,
  formatProbabilityPct,
  formatQuoteCents,
  formatSignedUsdDelta,
  formatUsd,
} from './format';
import { computeDynamicLevels } from './levels';
import {
  buildWindowExportArtifact,
  parseImportedContent,
} from './evidence';
import {
  DEC_9_2026_FORWARD_BENCHMARK,
  computeSessionPerformance,
} from './performance';
import {
  deduplicateTrades,
  enrichTrade,
  filterBtcExchangeTrades,
  filterLargeKalshiTrades,
} from './trades';
import {
  OPENING_CLOCK_MS,
  OPENING_FIXTURE_REPORT,
  getDemoDataset,
  resolveDemoActiveReport,
} from '../providers/demo';
import { sliceBundleAtClock } from '../providers/replay';

test('opening fixture math produces exact expected display values and NO TRADE explanation', () => {
  const evaluated = evaluateDecisionReport({
    report: OPENING_FIXTURE_REPORT,
    clockMs: OPENING_CLOCK_MS,
    provenance: 'demo',
    settings: DEFAULT_SETTINGS,
  });

  assert.equal(evaluated.timeRemainingSeconds, 402);
  assert.equal(formatCountdownMmSs(evaluated.timeRemainingSeconds), '06:42');
  assert.equal(evaluated.signedDistanceToTarget, 52.18);
  assert.equal(formatSignedUsdDelta(evaluated.signedDistanceToTarget), '+$52.18');
  assert.equal(formatProbabilityPct(evaluated.raw?.model_probability_up), '61%');
  assert.equal(evaluated.yesMidpoint, 0.58);
  assert.equal(formatProbabilityPct(evaluated.yesMidpoint), '58%');
  assert.equal(evaluated.modelVsMidpointPp, 3);
  assert.equal(formatPercentagePoints(evaluated.modelVsMidpointPp), '+3 pp');
  assert.equal(formatEdgeCents(evaluated.raw?.yes_net_edge), '0¢');
  assert.equal(formatEdgeCents(evaluated.raw?.no_net_edge), '-6¢');
  assert.equal(evaluated.displayedRecommendation, 'NO TRADE');
  assert.equal(evaluated.isSuppressed, false);
  assert.equal(evaluated.eligibility.eligible, false);
  assert.equal(evaluated.paperPlanAvailable, false);
});

test('preserves zero, negative, and null distinctly with no NaN or invented values', () => {
  assert.equal(formatEdgeCents(0), '0¢');
  assert.equal(formatEdgeCents(-0.06), '-6¢');
  assert.equal(formatEdgeCents(0.03, { withUnit: true }), '3¢ / contract');
  assert.equal(formatEdgeCents(null), UNAVAILABLE);
  assert.equal(formatEdgeCents(Number.NaN), UNAVAILABLE);

  assert.equal(formatQuoteCents(0.59), '59¢');
  assert.equal(formatQuoteCents(0), '0¢');
  assert.equal(formatQuoteCents(null), UNAVAILABLE);

  assert.equal(formatUsd(0), '$0.00');
  assert.equal(formatUsd(null), UNAVAILABLE);
  assert.equal(formatSignedUsdDelta(0), '$0.00');
  assert.equal(formatSignedUsdDelta(-12.4), '-$12.40');
  assert.equal(formatSignedUsdDelta(null), UNAVAILABLE);
});

test('rejects crossed quotes and suppresses directional display without substituting last trade', () => {
  assert.equal(computeSameSideMidpoint(0.61, 0.59), null);
  assert.equal(computeSameSideMidpoint(0.57, null), null);
  assert.equal(computeSameSideMidpoint(0.57, 0.59), 0.58);

  const evaluated = evaluateDecisionReport({
    report: {
      ...OPENING_FIXTURE_REPORT,
      yes_bid: 0.62,
      yes_ask: 0.58,
      recommendation: 'BUY YES',
    },
    clockMs: OPENING_CLOCK_MS,
    provenance: 'demo',
    settings: DEFAULT_SETTINGS,
  });

  assert.equal(evaluated.yesMidpoint, null);
  assert.equal(evaluated.displayedRecommendation, 'NO TRADE');
  assert.equal(evaluated.isSuppressed, true);
  assert.ok(evaluated.suppressionReasons.some((r) => r.code === 'CROSSED_QUOTES'));
});

test('suppresses stale decision sources while keeping inactive trade tape non-fatal', () => {
  const staleClock = OPENING_CLOCK_MS + 45_000; // 45s > 30s timeout
  const evaluated = evaluateDecisionReport({
    report: {
      ...OPENING_FIXTURE_REPORT,
      recommendation: 'BUY YES',
      yes_net_edge: 0.04,
    },
    clockMs: staleClock,
    provenance: 'connected',
    settings: DEFAULT_SETTINGS,
  });

  assert.equal(evaluated.isStale, true);
  assert.equal(evaluated.sourceAgeSeconds, 45);
  assert.equal(evaluated.displayedRecommendation, 'NO TRADE');
  assert.equal(evaluated.isSuppressed, true);
  assert.ok(evaluated.suppressionReasons.some((r) => r.code === 'STALE_DECISION'));

  const feeds = evaluateFeedHealth({
    clockMs: OPENING_CLOCK_MS,
    settings: DEFAULT_SETTINGS,
    decisionTimestampUtc: OPENING_FIXTURE_REPORT.timestamp,
    decisionReceivedUtc: OPENING_FIXTURE_REPORT.timestamp,
    decisionSource: 'kalshi_api',
    candleTimestampUtc: '2026-12-09T14:08:00Z',
    candleReceivedUtc: OPENING_FIXTURE_REPORT.timestamp,
    candleSource: 'kalshi_api',
    tradeTimestampUtc: '2026-12-09T14:01:00Z', // 438s old -> inactive tape
    tradeReceivedUtc: OPENING_FIXTURE_REPORT.timestamp,
    tradeSource: 'kalshi_api',
    connectionOnline: true,
  });

  const tradeFeed = feeds.find((f) => f.feed === 'trades');
  assert.equal(tradeFeed?.status, 'inactive_ok');
});

test('detects ticker mismatch, rejects approved_for_execution=true, and enforces connected eligibility rules', () => {
  const mismatch = evaluateDecisionReport({
    report: { ...OPENING_FIXTURE_REPORT, recommendation: 'BUY YES' },
    clockMs: OPENING_CLOCK_MS,
    provenance: 'connected',
    settings: DEFAULT_SETTINGS,
    expectedTicker: 'KXBTC15M-DEMO-999',
  });
  assert.equal(mismatch.displayedRecommendation, 'NO TRADE');
  assert.ok(mismatch.suppressionReasons.some((r) => r.code === 'TICKER_MISMATCH'));

  const execEnabled = evaluateDecisionReport({
    report: {
      ...OPENING_FIXTURE_REPORT,
      recommendation: 'BUY YES',
      approved_for_execution: true,
    },
    clockMs: OPENING_CLOCK_MS,
    provenance: 'connected',
    settings: DEFAULT_SETTINGS,
  });
  assert.equal(execEnabled.displayedRecommendation, 'NO TRADE');
  assert.ok(execEnabled.suppressionReasons.some((r) => r.code === 'EXECUTION_ENABLED_REJECTED'));

  // Eligibility: connected + kalshi_api + counts_as_edge_evidence=true -> eligible
  const eligible = evaluateDecisionReport({
    report: {
      ...OPENING_FIXTURE_REPORT,
      settlement_index_source: 'kalshi_api',
      counts_as_edge_evidence: true,
    },
    clockMs: OPENING_CLOCK_MS,
    provenance: 'connected',
    settings: DEFAULT_SETTINGS,
  });
  assert.equal(eligible.eligibility.eligible, true);

  // File-drop import MUST NEVER be promoted to verified even if report claims kalshi_api + true
  const importedClaim = evaluateDecisionReport({
    report: {
      ...OPENING_FIXTURE_REPORT,
      settlement_index_source: 'kalshi_api',
      counts_as_edge_evidence: true,
    },
    clockMs: OPENING_CLOCK_MS,
    provenance: 'imported',
    settings: DEFAULT_SETTINGS,
  });
  assert.equal(importedClaim.eligibility.eligible, false);
  assert.equal(importedClaim.eligibility.engineSourceClaim, 'kalshi_api');
});

test('countdown clamps at zero and atomic rollover clears expired contract without carryover', () => {
  assert.equal(
    computeTimeRemainingSeconds('2026-12-09T14:15:00Z', Date.parse('2026-12-09T14:15:40Z')),
    0
  );

  const { bundle } = getDemoDataset();

  // Before 14:15:00Z -> DEMO-001
  const before = resolveDemoActiveReport({
    bundle,
    clockMs: Date.parse('2026-12-09T14:14:55Z'),
    scenario: 'rollover',
  });
  assert.equal(before.activeReport?.contract_ticker, 'KXBTC15M-DEMO-001');
  assert.equal(before.activeReport?.target_price, 94300);

  // At 14:15:05Z -> atomically rolled over to DEMO-002 with new strike
  const after = resolveDemoActiveReport({
    bundle,
    clockMs: Date.parse('2026-12-09T14:15:05Z'),
    scenario: 'rollover',
  });
  assert.equal(after.activeReport?.contract_ticker, 'KXBTC15M-DEMO-002');
  assert.equal(after.activeReport?.target_price, 94365);

  // Past 14:45:00Z (no next report available) -> null -> "AWAITING NEXT MARKET"
  const afterAll = resolveDemoActiveReport({
    bundle,
    clockMs: Date.parse('2026-12-09T14:45:10Z'),
    scenario: 'rollover',
  });
  assert.equal(afterAll.activeReport, null);
  const awaiting = evaluateDecisionReport({
    report: afterAll.activeReport,
    clockMs: Date.parse('2026-12-09T14:45:10Z'),
    provenance: 'demo',
    settings: DEFAULT_SETTINGS,
  });
  assert.equal(awaiting.displayedRecommendation, 'AWAITING NEXT MARKET');
  assert.equal(awaiting.primaryReason, 'Awaiting next market.');
});

test('replay has zero look-ahead for candles, decisions, dynamic levels, and outcomes', () => {
  const { bundle } = getDemoDataset();
  const earlyClock = Date.parse('2026-12-09T14:08:18Z');
  const lateClock = Date.parse('2026-12-09T14:37:00Z');

  const lateSlice = sliceBundleAtClock(bundle, lateClock);
  const earlySlice = sliceBundleAtClock(bundle, earlyClock);

  assert.ok(lateSlice.visibleOutcomes.length >= 2);
  assert.equal(earlySlice.visibleOutcomes.length, 0);

  // Every visible candle, trade, decision, and dynamic level in earlySlice must be <= earlyClock
  const earlySec = Math.floor(earlyClock / 1000);
  for (const c of earlySlice.visibleCandles) {
    assert.ok(c.time_sec <= earlySec);
  }
  for (const d of earlySlice.visibleDecisions) {
    assert.ok(Date.parse(d.timestamp) <= earlyClock);
  }
  for (const t of earlySlice.visibleTrades) {
    assert.ok(t.time_sec <= earlySec);
  }
  for (const lvl of earlySlice.visibleLevels) {
    assert.ok(lvl.confirmedTimeSec <= earlySec);
  }

  // Verify 2-bar swing confirmation strictly with synthetic 5-bar pivot
  const synthCandles = [0, 1, 2, 3, 4].map((i) => ({
    time_utc: new Date(Date.parse('2026-12-09T14:00:00Z') + i * 60_000).toISOString(),
    time_sec: Math.floor(Date.parse('2026-12-09T14:00:00Z') / 1000) + i * 60,
    open: 94000,
    high: i === 2 ? 94200 : 94050,
    low: 93950,
    close: 94000,
    volume: 10,
    source: 'test',
  }));
  // Before bar 4 finishes closing (14:04:59Z), pivot at bar 2 (14:02) MUST NOT be visible
  const beforeConfirm = computeDynamicLevels({
    candles: synthCandles,
    clockMs: Date.parse('2026-12-09T14:04:59Z'),
  });
  assert.equal(beforeConfirm.length, 0);

  // At 14:05:00Z (after bar 4 closes), pivot high at 94200 is confirmed
  const afterConfirm = computeDynamicLevels({
    candles: synthCandles,
    clockMs: Date.parse('2026-12-09T14:05:00Z'),
  });
  assert.equal(afterConfirm.length, 1);
  assert.equal(afterConfirm[0].price, 94200);
  assert.equal(afterConfirm[0].origin, 'chart_heuristic');
});

test('malformed imports are rejected cleanly and valid export->reimport roundtrips without mixing demo', () => {
  // Wrong extension
  const badExt = parseImportedContent({ fileName: 'notes.txt', content: '{}' });
  assert.equal(badExt.bundle, null);
  assert.ok(badExt.error?.includes('Unsupported file type'));

  // JSONL with one valid row, one malformed JSON line, and one execution-enabled row
  const jsonl = [
    JSON.stringify(OPENING_FIXTURE_REPORT),
    '{not valid json',
    JSON.stringify({ ...OPENING_FIXTURE_REPORT, timestamp: '2026-12-09T14:09:00Z', approved_for_execution: true }),
  ].join('\n');

  const parsed = parseImportedContent({ fileName: 'monitor.jsonl', content: jsonl });
  assert.ok(parsed.bundle);
  assert.equal(parsed.acceptedDecisions, 1);
  assert.equal(parsed.rejectedRows.length, 2);
  assert.equal(parsed.bundle.candles.length, 0);
  assert.equal(parsed.bundle.trades.length, 0);
  assert.equal(parsed.bundle.candlesMode, 'sampled_decisions_only');

  // Roundtrip export -> reimport
  const { bundle } = getDemoDataset();
  const evaluated = evaluateDecisionReport({
    report: OPENING_FIXTURE_REPORT,
    clockMs: OPENING_CLOCK_MS,
    provenance: 'demo',
    settings: DEFAULT_SETTINGS,
  });
  const exported = buildWindowExportArtifact({
    provenance: 'demo',
    view: 'terminal',
    label: 'Demo Export',
    clockMs: OPENING_CLOCK_MS,
    evaluated,
    allDecisions: bundle.decisions,
    allCandles: bundle.candles,
    allTrades: bundle.trades,
  });
  assert.equal(exported.schema_version, 'btc15.window_export.v1');
  assert.equal(exported.provenance.credentials_included, false);

  const reimported = parseImportedContent({
    fileName: 'KXBTC15M-DEMO-001-export.json',
    content: JSON.stringify(exported),
  });
  assert.ok(reimported.bundle);
  assert.equal(reimported.bundle.provenance, 'imported');
  assert.ok(reimported.acceptedDecisions >= 1);
  assert.equal(
    reimported.bundle.decisions[reimported.bundle.decisions.length - 1].contract_ticker,
    'KXBTC15M-DEMO-001'
  );
});

test('trade deduplication, premium vs payout math, and Kalshi vs BTC exchange separation', () => {
  const { bundle } = getDemoDataset();
  const duplicated = [...bundle.trades, bundle.trades[0], bundle.trades[1]];
  const deduped = deduplicateTrades(duplicated);
  assert.equal(deduped.length, bundle.trades.length);

  const kalshiLarge = filterLargeKalshiTrades({
    trades: duplicated,
    activeTicker: 'KXBTC15M-DEMO-001',
    minContracts: 100,
    minPremiumUsd: 50,
  });
  assert.ok(kalshiLarge.every((t) => t.venue_kind === 'kalshi_contract'));
  assert.ok(kalshiLarge.every((t) => t.contract_ticker === 'KXBTC15M-DEMO-001'));

  const knownYes = enrichTrade({
    trade_id: 't1',
    timestamp: '2026-12-09T14:07:00Z',
    time_sec: 1765289220,
    contract_ticker: 'KXBTC15M-DEMO-001',
    venue: 'Kalshi',
    venue_kind: 'kalshi_contract',
    side: 'YES',
    price: 0.59,
    quantity: 100,
    source: 'test',
  });
  assert.equal(knownYes.premiumUsd, 59);
  assert.equal(knownYes.maxPayoutUsd, 100);

  const unknownSide = enrichTrade({ ...knownYes, side: 'UNKNOWN' });
  assert.equal(unknownSide.premiumUsd, null);

  const btcSpot = filterBtcExchangeTrades(duplicated);
  assert.ok(btcSpot.length > 0);
  assert.ok(btcSpot.every((t) => t.venue_kind === 'btc_exchange'));
});

test('disconnected mode retains timestamped values and suppresses directional call', () => {
  const disconnectedEval = evaluateDecisionReport({
    report: {
      ...OPENING_FIXTURE_REPORT,
      recommendation: 'BUY YES',
      yes_net_edge: 0.04,
      settlement_index_source: 'kalshi_api',
      counts_as_edge_evidence: true,
    },
    clockMs: OPENING_CLOCK_MS,
    provenance: 'connected',
    settings: DEFAULT_SETTINGS,
    disconnected: true,
  });

  assert.equal(disconnectedEval.raw?.recommendation, 'BUY YES'); // Preserved for audit
  assert.equal(disconnectedEval.displayedRecommendation, 'NO TRADE'); // Suppressed
  assert.equal(disconnectedEval.isSuppressed, true);
  assert.ok(disconnectedEval.suppressionReasons.some((r) => r.code === 'DISCONNECTED'));
});

test('decision history groups by contract ticker and historical benchmark figures match forward packet', () => {
  const { bundle } = getDemoDataset();
  const history = buildContractDecisionHistory({
    reports: bundle.decisions,
    clockMs: Date.parse('2026-12-09T14:40:00Z'),
    provenance: 'demo',
    settings: DEFAULT_SETTINGS,
  });

  // 3 distinct contracts across 10 decision ticks
  assert.equal(history.length, 3);
  const w1 = history.find((h) => h.contract_ticker === 'KXBTC15M-DEMO-001');
  assert.equal(w1?.updateCount, 5);

  const perf = computeSessionPerformance({
    provenance: 'demo',
    decisions: bundle.decisions,
    outcomes: bundle.outcomes,
    clockMs: Date.parse('2026-12-09T14:35:00Z'), // Only DEMO-001 and DEMO-002 closed
  });
  assert.equal(perf.prespecifiedForecasts, 3);
  assert.equal(perf.closedPaperPositions, 1);

  assert.equal(DEC_9_2026_FORWARD_BENCHMARK.scheduledWindows, 672);
  assert.equal(DEC_9_2026_FORWARD_BENCHMARK.usableWindows, 604);
  assert.equal(DEC_9_2026_FORWARD_BENCHMARK.missingWindows, 68);
  assert.equal(DEC_9_2026_FORWARD_BENCHMARK.strategies[0].simulatedClosedPnlUsd, -138.17);
  assert.equal(DEC_9_2026_FORWARD_BENCHMARK.strategies[1].simulatedClosedPnlUsd, -52.23);
});
