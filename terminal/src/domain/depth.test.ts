import assert from 'node:assert/strict';
import test from 'node:test';
import { getDemoDataset, OPENING_FIXTURE_REPORT as sample } from '../providers/demo';
import { sliceBundleAtClock } from '../providers/replay';
import { liquidityGrid, parseBooks } from './depth';
import { parseImportedContent } from './evidence';
import { computeSessionPerformance } from './performance';

const start = Date.parse(sample.open_time_utc);
const ts = Date.parse(sample.timestamp);
const first = { ticker: sample.contract_ticker, receivedAt: ts, yes: [{ price: .43, size: 14 }], no: [] };
const next = { ...first, receivedAt: ts + 2000, yes: [{ price: .43, size: 2.25 }, { price: .42, size: 1 }] };

test('replay only presents received books inside the matching window and the heatmap leaves gaps', () => {
  const { bundle } = parseImportedContent({ fileName: 'export.json', content: JSON.stringify({
    schema_version: 'btc15.window_export.v1', window_decisions: [sample],
    window_books: [next, first, first, { ...next, ticker: 'OTHER' }, { ...next, receivedAt: start + 900000 }],
  }) });
  assert.ok(bundle);
  assert.deepEqual(sliceBundleAtClock(bundle, ts - 1).books, []);
  assert.deepEqual(sliceBundleAtClock(bundle, ts).books, [first]);
  assert.deepEqual(sliceBundleAtClock(bundle, ts + 2000).books, [first, next]);
  assert.deepEqual(sliceBundleAtClock(bundle, start + 900000).books, []);
  const grid = liquidityGrid([first, next], start, 'yes');
  assert.equal(grid[33]?.sizes[8], 3.25);
  assert.equal(grid[32], null);
  assert.equal(grid[34], null);
  assert.equal(liquidityGrid([first], start, 'no')[33]?.sizes[8], 0);
});

test('malformed and conflicting depth is excluded', () => {
  for (const yes of [[null], [{ price: -1, size: 1 }], [{ price: 1, size: 3 }],
    [{ price: .5, size: 0 }], [...first.yes, ...first.yes]]) {
    assert.deepEqual(parseBooks([{ ...first, yes }], [sample]), []);
  }
  assert.deepEqual(parseBooks([first, { ...first, yes: [] }], [sample]), []);
});

test('paper history counts closed results by close, including flats, and excludes future outcomes', () => {
  const { bundle } = getDemoDataset();
  const outcomes = bundle.outcomes.map((o, i) => ({ ...o, exit_status: 'closed' as const,
    paper_closed_pnl: [4, -6, 0][i] })).reverse();
  const summary = (clockMs: number) => computeSessionPerformance({
    provenance: 'imported', clockMs, decisions: [...bundle.decisions].reverse(), outcomes,
  });
  assert.equal(summary(ts - 1).afterCostPnlUsd, null);
  const firstReport = Math.min(...bundle.decisions.map(row => Date.parse(row.timestamp)));
  assert.equal(summary(firstReport - 1).prespecifiedForecasts, 0);
  assert.equal(summary(firstReport).prespecifiedForecasts, 1);
  assert.equal(summary(start + 900000).afterCostPnlUsd, 4);
  const result = summary(start + 2700000);
  assert.deepEqual(result.closes.map(row => row.cumulative), [4, -2, -2]);
  assert.equal(result.maxDrawdownUsd, 6);
  assert.equal(result.winRate, 33.3);
  assert.equal(result.meanPnl, -.67);
  assert.deepEqual([result.wins, result.losses, result.flat], [1, 1, 1]);
});

test('imports exclude invalid, duplicate and mismatched outcomes without crashing replay', () => {
  const { bundle } = getDemoDataset();
  const [a, b, c] = bundle.outcomes;
  const parsed = parseImportedContent({ fileName: 'results.json', content: JSON.stringify({
    decisions: bundle.decisions, outcomes: [null, 2, b, b, { ...c, close_time_utc: a.close_time_utc },
      { ...c, paper_closed_pnl: '5' }, a],
  }) });
  assert.deepEqual(parsed.bundle?.outcomes, [a]);
  assert.equal(parsed.rejectedRows.length, 5);
});
