import assert from 'node:assert/strict';
import { once } from 'node:events';
import { mkdtemp, mkdir, rename, rm, symlink, writeFile } from 'node:fs/promises';
import { tmpdir } from 'node:os';
import { join } from 'node:path';
import test from 'node:test';
import express from 'express';
import { OPENING_FIXTURE_REPORT as sample } from '../src/providers/demo.ts';
import { monitorReports, parseImportedContent } from '../src/domain/evidence.ts';
import { sliceBundleAtClock } from '../src/providers/replay.ts';
import { activeReports, collectorRouter, loopbackGuard, tickDirectories, tickName } from './collector.ts';

const now = Date.parse(sample.timestamp);
const tick = (row = sample) => ({
  timestamp: row.timestamp, approved_for_execution: false, series: 'KXBTC15M',
  decisions: [row], count: 1,
});
const later = { ...sample, timestamp: new Date(now + 15_000).toISOString(), settlement_index: 94001 };

test('requires an explicit paper lock on both layers and a valid 15-minute observation', () => {
  assert.equal(monitorReports(tick())?.[0].settlement_index, sample.settlement_index);
  assert.equal(monitorReports(tick(later), now), null);
  for (const invalid of [
    { ...tick(), approved_for_execution: true }, { ...tick(), count: 2 },
    { ...tick(), approved_for_execution: undefined }, tick({ ...sample, approved_for_execution: true }),
    tick({ ...sample, series: 'OTHER' }), tick({ ...sample, timestamp: sample.close_time_utc }),
    tick({ ...sample, recommendation: 'UNKNOWN' }), tick({ ...sample, open_time_utc: 'bad' }),
  ]) {
    assert.equal(monitorReports(invalid), null);
    assert.equal(parseImportedContent({ fileName: 'tick.json', content: JSON.stringify(invalid) }).bundle, null);
  }
});

test('Replay accepts envelopes in a batch or JSONL and hides future observations', () => {
  const inputs = [tick(later), tick(), tick()];
  for (const content of [JSON.stringify(inputs), inputs.map(row => JSON.stringify(row)).join('\n')]) {
    const { bundle } = parseImportedContent({ content, fileName: 'ticks.jsonl' });
    assert.ok(bundle);
    assert.equal(bundle.provenance, 'imported');
    assert.equal(bundle.decisions.length, 2);
    assert.equal(sliceBundleAtClock(bundle, now - 1).visibleDecisions.length, 0);
    assert.equal(sliceBundleAtClock(bundle, now).sampledDecisionPoints.length, 1);
    assert.equal(sliceBundleAtClock(bundle, now + 15000).activeReport?.settlement_index, 94001);
  }
});

test('future ticks and expired markets disappear, ambiguous markets and conflicts fail closed', () => {
  assert.deepEqual(activeReports([sample, sample, later], now), [sample]);
  assert.deepEqual(activeReports([sample], Date.parse(sample.close_time_utc)), []);
  assert.throws(() => activeReports([sample, { ...sample, target_price: 1 }], now));
  assert.throws(() => activeReports([sample, { ...sample, contract_ticker: 'KXBTC15M-OTHER' }], now));
  assert.deepEqual(tickDirectories({ KXBTC15M_OUTPUT_DIR: '/specific' }), ['/specific']);
  assert.deepEqual(tickDirectories({ BTC_KALSHI_LOCAL_ROOT: '/b', BTC_KALSHI_REMOTE_ROOT: '/a' }),
    ['/a/live_outputs/kxbtc15m', '/b/live_outputs/kxbtc15m']);
});

test('local GET routes isolate file access, recover after unmount and reject conflicting copies', async t => {
  const root = await mkdtemp(join(tmpdir(), 'btc15-'));
  t.after(() => rm(root, { recursive: true, force: true }));
  const a = join(root, 'a'), b = join(root, 'b');
  await mkdir(a);
  await mkdir(b);
  const file = join(a, tickName(now));
  await writeFile(join(root, 'outside'), JSON.stringify(tick()));
  await symlink(join(root, 'outside'), join(a, tickName(now - 1000)));
  await writeFile(join(a, tickName(now - 2000)), ' '.repeat(140000));
  await writeFile(file, '{');
  let clock = now;
  const app = express();
  const server = app.listen(0, '127.0.0.1');
  t.after(() => { server.close(); });
  await once(server, 'listening');
  const addr = server.address();
  assert.ok(addr && typeof addr !== 'string');
  app.use(loopbackGuard(addr.port));
  app.use('/api/bridge', collectorRouter([a, b], () => clock, async active => ({
    ticker: active.contract_ticker, receivedAt: clock, spot: [], contracts: [], candles: [],
    book: { yes: [], no: [], receivedAt: clock },
  })));
  const get = (path: string, init?: RequestInit) =>
    fetch('http://127.0.0.1:' + addr.port + '/api/bridge/' + path, init);
  assert.equal((await get('history')).status, 503);
  assert.equal((await get('history', { method: 'POST' })).status, 405);
  assert.equal((await get('status', { headers: { origin: 'https://other.invalid' } })).status, 403);
  assert.equal((await get('history?path=outside')).status, 400);
  assert.equal((await get('market?ticker=OTHER')).status, 400);
  assert.equal((await get('market', { method: 'POST' })).status, 405);
  assert.equal((await get('unknown')).status, 404);
  assert.equal((await get('status')).headers.get('cache-control'), 'no-store');
  await writeFile(file, JSON.stringify(tick()));
  assert.equal((await (await get('decision/latest')).json()).timestamp, sample.timestamp);
  clock += 15000;
  await writeFile(join(a, tickName(clock)), JSON.stringify(tick(later)));
  assert.equal((await (await get('history')).json()).decisions.length, 2);
  assert.equal((await (await get('health')).json()).decision_timestamp_utc, later.timestamp);
  if (process.env.BTC15_OFFLINE !== '1') {
    assert.equal((await (await get('market')).json()).ticker, sample.contract_ticker);
    assert.equal((await (await get('health')).json()).book_received_utc, later.timestamp);
  } else {
    assert.equal((await get('market')).status, 404);
  }
  await rename(a, join(root, 'offline'));
  assert.equal((await get('history')).status, 503);
  assert.equal((await (await get('health')).json()).book_received_utc, null);
  await rename(join(root, 'offline'), a);
  assert.equal((await get('history')).status, 200);
  await writeFile(join(b, tickName(clock)), JSON.stringify(tick({ ...later, settlement_index: 1 })));
  assert.equal((await get('history')).status, 409);
  clock = Date.parse(sample.close_time_utc);
  assert.equal((await get('history')).status, 503);
});
