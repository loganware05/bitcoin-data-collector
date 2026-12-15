import assert from 'node:assert/strict';
import test from 'node:test';
import { timedDecision, experimentHealth, netHistory, summarize, type Experiment, type ExperimentTrade } from './experiment.ts';

const trade: ExperimentTrade = {
  arm: 'original', ticker: 'KXBTC15M-TEST', open: 0, signal: 1000, side: 'no', ask: 0.5, status: 'closed',
  reason: '', price: 0.5, fee: 0.1, outcome: 'no', settled: 901000, net: 2.4,
};

test('pending is distinct from break-even and a correct side can lose after fees', () => {
  assert.equal(summarize([]).net, null);
  const results = summarize([{ ...trade, price: 0.99, net: -0.05 }, { ...trade, price: 0.97, net: 0.05 }]);
  assert.equal(results.net, 0);
  assert.equal(results.correct, 2);
  assert.equal(results.wins, 1);
  assert.equal(results.losses, 1);
});

test('settlement series line up in time without combining arms or realizing missed and pending trades', () => {
  assert.deepEqual(netHistory([
    { ...trade, settled: 1801000, net: -0.55 }, { ...trade, arm: 'cap' }, trade,
    { ...trade, arm: 'timed', status: 'missed', net: null }, { ...trade, status: 'open', net: null, settled: null },
  ]), [
    { time: 901000, totals: { original: 2.4, timed: null, cap: 2.4 } },
    { time: 1801000, totals: { original: 1.85, timed: null, cap: 2.4 } },
  ]);
});

test('delayed worker, delayed samples, settlement grace and terminal states are distinct', () => {
  const zero = summarize([]);
  const run: Experiment = { start: 0, end: 604800000, updated: 100000, phase: 'Observing',
    lastSample: 0, missing: 0, limited: 0, completed: 0, trades: [], summary: { original: zero, cap: zero, timed: zero } };
  assert.equal(experimentHealth({ ...run, lastSample: null }, 20000), 'Awaiting first sample');
  assert.equal(experimentHealth(run, 100000), 'Feed delayed');
  assert.equal(experimentHealth(run, 200000), 'Worker delayed');
  assert.equal(experimentHealth({ ...run, phase: 'Awaiting settlement' }, 110000), 'Awaiting settlement');
  for (const phase of ['Complete', 'Stopped', 'Closed with pending outcomes'] as const) {
    assert.equal(experimentHealth({ ...run, phase }, 1000000000), phase);
  }
});

test('timed decisions are confined to a fresh current market and the inclusive window', () => {
  const zero = summarize([]);
  const timed: ExperimentTrade = { ...trade, arm: 'timed', status: 'missed', signal: 420000 };
  function select(now: number, trades: ExperimentTrade[] = [], override: Partial<Experiment> = {}) {
    return timedDecision({ start: 0, end: 604800000, updated: now, lastSample: now, phase: 'Observing',
      summary: { timed: zero, original: zero, cap: zero }, missing: 0, limited: 0, completed: 0,
      trades, ...override }, trade.ticker, 900000, now);
  }
  assert.match(String(select(419999)), /Waiting/);
  assert.match(String(select(420000, [trade])), /Watching/);
  assert.equal(select(420000, [timed]), timed);
  const yes = { ...timed, signal: 720000, side: 'yes' as const };
  assert.equal(select(720000, [yes]), yes);
  assert.equal(select(720001, [yes]), yes);
  assert.match(String(select(720001)), /closed/);
  for (const signal of [419999, 720001]) {
    assert.match(String(select(730000, [{ ...timed, signal }])), /unavailable/);
  }
  for (const override of [{ updated: 1000 }, { lastSample: null }, { lastSample: 1000 }, { phase: 'Stopped' as const }]) {
    assert.match(String(select(500000, [timed], override)), /unavailable/);
  }
  assert.match(String(select(500000, [{ ...timed, ticker: 'OTHER' }])), /unavailable/);
  assert.match(String(select(900000, [timed])), /No current/);
  assert.match(String(timedDecision(null, trade.ticker, 900000, 500000)), /unavailable/);
});
