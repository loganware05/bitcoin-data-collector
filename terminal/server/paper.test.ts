import assert from 'node:assert/strict';
import test, { type TestContext } from 'node:test';
import { mkdtempSync, rmSync, symlinkSync } from 'node:fs';
import { tmpdir } from 'node:os';
import { join } from 'node:path';
import { once } from 'node:events';
import express from 'express';
import { OPENING_FIXTURE_REPORT as sample } from '../src/providers/demo.ts';
import { attempt, eligible, settle } from './paperModel.ts';
import { PaperTracker, paperDirectory } from './paperTracker.ts';
import { collectorRouter } from './collector.ts';
import { KALSHI } from './market.ts';

const ts = Date.parse(sample.timestamp);
const close = Date.parse(sample.close_time_utc);
const iso = (ms: number) => new Date(ms).toISOString();
const decision = { ...sample, recommendation: 'BUY YES', model_probability_up: .83, model_probability_down: .17,
  yes_net_edge: .22, net_edge: .22, liquidity_score: .8, forecast_confidence: .85,
  settlement_index_source: 'cf_benchmarks', counts_as_edge_evidence: true };
const book = { receivedAt: ts, yes: [{ price: .57, size: 2.75 }], no: [{ price: .41, size: 20 }] };
const depth = { orderbook_fp: { yes_dollars: [['0.57', '2.75']], no_dollars: [['0.41', '20']] } };
const market = { ticker: decision.contract_ticker, status: 'finalized', close_time: iso(close),
  settlement_ts: iso(close + 5000), expiration_value: '94330.00', floor_strike: decision.target_price,
  settlement_value_dollars: '1.0000', result: 'yes' };

function temp(t: TestContext) {
  const directory = mkdtempSync(join(tmpdir(), 'btc15-sim-'));
  t.after(() => rmSync(directory, { recursive: true, force: true }));
  return directory;
}

test('admit only current paper-qualified, consistent KXBTC15M signals', () => {
  assert.equal(eligible(decision, ts), true);
  for (const patch of [{ recommendation: 'NO TRADE' }, { approved_for_execution: true }, { net_edge: .199 },
    { forecast_confidence: .64 }, { liquidity_score: null }, { bid_ask_spread: .06 },
    { counts_as_edge_evidence: false }, { settlement_index_source: 'fixture' },
    { settlement_index: null }, { contract_ticker: 'KXBTC15M-../other' }, { fee_per_contract: null },
    { model_probability_up: .5, model_probability_down: .5 }, { yes_ask: null }, { yes_bid: .61 }]) {
    assert.equal(eligible({ ...decision, ...patch }, ts), false, JSON.stringify(patch));
  }
  assert.equal(eligible(decision, ts - 1), false);
  assert.equal(eligible(decision, ts + 30001), false);
  assert.equal(eligible({ ...decision, timestamp: iso(close - 10000) }, close - 10000), false);
});

test('YES, NO, partial and no-fill pricing use fresh opposing bids and subtract costs once', () => {
  const yes = attempt(decision, book, ts)!;
  assert.deepEqual([yes.side, yes.quantity, yes.price, yes.fees, yes.slippage], ['YES', 5, .59, .1, .001475]);
  assert.equal(settle(yes, { market }, close + 5000)?.net, 1.948525);
  const no = attempt({ ...decision, recommendation: 'BUY NO', model_probability_up: .33,
    model_probability_down: .67, no_net_edge: .22 }, book, ts)!;
  assert.deepEqual([no.quantity, no.price, no.reason], [2, .43, 'partial']);
  assert.equal(settle(no, { market }, close + 5000)?.net, -.90043);
  const down = { ...market, result: 'no', expiration_value: '94299.99', settlement_value_dollars: '0.0000' };
  assert.equal(settle(no, { market: down }, close + 5000)?.net, 1.09957);
  assert.equal(attempt(decision, { ...book, no: [{ price: .40, size: 20 }] }, ts)?.quantity, 0);
  assert.equal(attempt(decision, { ...book, no: [{ price: .41, size: .9 }] }, ts)?.quantity, 0);
  assert.equal(attempt(decision, { ...book, yes: [] }, ts), null);
  assert.equal(attempt(decision, { ...book, no: [{ price: .44, size: 20 }] }, ts), null);
  assert.equal(attempt(decision, book, ts + 5001), null);
  assert.equal(attempt(decision, { ...book, receivedAt: ts + 1 }, ts), null);
});

test('ambiguous, mismatched, future and nonfinal settlement evidence stays pending', () => {
  const position = attempt(decision, book, ts)!;
  for (const patch of [{ ticker: 'OTHER' }, { result: 'void' }, { status: 'closed' }, { floor_strike: 1 },
    { settlement_ts: iso(close - 1) }, { close_time: iso(close + 1) }, { settlement_value_dollars: '0.0000' },
    { expiration_value: '0' }, { expiration_value: '90000' }]) {
    assert.equal(settle(position, { market: { ...market, ...patch } }, close + 5000), null);
  }
  assert.equal(settle(position, { market }, close + 4999), null);
  assert.equal(settle(position, { market }, ts), null);
});

test('repeat ticks and restarts preserve a single fill and retry settlements without new reports', async t => {
  const dir = temp(t);
  let clock = ts;
  const calls: string[] = [];
  const request: typeof fetch = async (input, init) => {
    assert.equal(init?.method, 'GET');
    assert.equal(init?.redirect, 'error');
    calls.push(String(input));
    if (calls.length === 1) return Response.json(depth);
    if (calls.length === 2) return new Response(null, { status: 503 });
    return Response.json({ market });
  };
  const tracker = new PaperTracker(dir, async () => [decision], () => clock, request);
  await Promise.all([tracker.tick(), tracker.tick()]);
  await tracker.tick();
  assert.equal(tracker.snapshot().positions.length, 1);
  assert.equal(tracker.snapshot().performance.afterCostPnlUsd, null);
  assert.deepEqual(calls, [KALSHI + '/' + market.ticker + '/orderbook?depth=10']);
  tracker.close();
  const resumed = new PaperTracker(dir, async () => [], () => clock, request);
  t.after(() => resumed.close());
  clock = close;
  await resumed.tick();
  assert.equal(resumed.snapshot().performance.unresolvedExits, 1);
  clock += 59999;
  await resumed.tick();
  assert.equal(calls.length, 2);
  clock++;
  await resumed.tick();
  await resumed.tick();
  assert.equal(calls.length, 3);
  assert.equal(calls[2], KALSHI + '/' + market.ticker);
  assert.equal(resumed.snapshot().performance.afterCostPnlUsd, 1.95);
  assert.equal(resumed.snapshot().performance.closedPaperPositions, 1);
  clock -= 1;
  assert.equal(resumed.snapshot().performance.afterCostPnlUsd, null);
});

test('missing depth retries, but an explicit missed fill ends the window and never settles', async t => {
  const dir = temp(t);
  let clock = ts;
  let count = 0;
  const worker = new PaperTracker(dir, async () => [decision], () => clock, async () => {
    if (!count++) throw new Error('outage');
    return Response.json({ orderbook_fp: { ...depth.orderbook_fp, no_dollars: [['0.4', '8']] } });
  });
  t.after(() => worker.close());
  await worker.tick();
  assert.equal(worker.snapshot().positions.length, 0);
  await worker.tick();
  await worker.tick();
  clock = close + 60000;
  await worker.tick();
  assert.equal(count, 2);
  assert.equal(worker.snapshot().positions[0].reason, 'price moved');
  assert.equal(worker.snapshot().performance.closedPaperPositions, 0);
  assert.equal(worker.snapshot().performance.unresolvedExits, 0);
});

test('unsettled exposure stops new entries after five markets', async t => {
  const dir = temp(t);
  let clock = ts;
  const worker = new PaperTracker(dir, async () => [{ ...decision, contract_ticker: 'KXBTC15M-' + clock,
    timestamp: iso(clock), open_time_utc: iso(clock - ts + close - 900000), close_time_utc: iso(clock - ts + close) }],
    () => clock, async () => Response.json(depth));
  t.after(() => worker.close());
  for (let i = 0; i < 6; i++) {
    await worker.tick();
    clock += 900000;
  }
  assert.equal(worker.snapshot().positions.length, 5);
  assert.match(worker.snapshot().message, /paused/);
});

test('offline and custom sources are isolated, unsafe ledger paths rejected, GET cannot trigger a tick', async t => {
  assert.equal(paperDirectory({ BTC15_OFFLINE: '1', BTC15_PAPER_DIR: '/tmp' }), null);
  assert.equal(paperDirectory({ BTC15_PAPER_TRACKER: '0' }), null);
  assert.equal(paperDirectory({ KXBTC15M_OUTPUT_DIR: '/tmp' }), null);
  const dir = temp(t);
  symlinkSync(dir, join(dir, 'link'));
  assert.throws(() => new PaperTracker(join(dir, 'link'), async () => []));
  const tracker = new PaperTracker(dir, async () => [decision], () => ts, async () => Response.json(depth));
  t.after(() => tracker.close());
  const app = express();
  app.use(collectorRouter([], () => ts, undefined, async () => [], () => tracker));
  const server = app.listen(0, '127.0.0.1');
  t.after(() => { server.close(); });
  await once(server, 'listening');
  const addr = server.address();
  assert.ok(addr && typeof addr !== 'string');
  const url = 'http://127.0.0.1:' + addr.port + '/paper';
  assert.equal((await fetch(url, { method: 'POST' })).status, 405);
  assert.equal((await fetch(url + '?ticker=other')).status, 400);
  assert.equal((await (await fetch(url)).json()).positions.length, 0);
  await tracker.tick();
  const data = await (await fetch(url)).json();
  assert.equal(data.positions.length, 1);
  assert.ok(!JSON.stringify(data).includes(dir));
});

test('shared Python snapshots use the opposing bid on each side', async () => {
  const { bookFrom } = await import('./market.ts');
  const { readFileSync } = await import('node:fs');
  const cases = JSON.parse(readFileSync(new URL(
    '../../tests/fixtures/kxbtc15m/quote_integrity.json', import.meta.url), 'utf8'));
  const down = { ...decision, recommendation: 'BUY NO' as const, model_probability_up: .33,
    model_probability_down: .67, no_net_edge: .22 };
  for (const sample of cases) {
    const parsed = bookFrom({ orderbook_fp: sample }, ts);
    for (const [report, expected] of [[decision, sample.yes], [down, sample.no]] as const) {
      const entry = parsed && attempt(report, parsed, ts);
      if (sample.blocked) assert.equal(entry, null);
      else assert.equal(entry?.price, expected);
    }
  }
});
