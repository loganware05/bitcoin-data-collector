import assert from 'node:assert/strict';
import { once } from 'node:events';
import { link, mkdir, mkdtemp, rm, symlink, writeFile } from 'node:fs/promises';
import { tmpdir } from 'node:os';
import { join } from 'node:path';
import test from 'node:test';
import express from 'express';
import { collectorRouter, loopbackGuard } from './collector.ts';
import { AmbiguousRun, experimentReader, parseExperiment } from './experiment.ts';

const header = 'arm,ticker,o,strike,signal,side,ask,status,reason,decision,received,price,fee,outcome,settled,net';
const common = 'KXBTC15M-TEST,2026-11-01T00:00:00Z,60000,2026-11-01T00:08:00Z,yes,0.5,';
const check = '2026-11-01T00:08:10Z,2026-11-01T00:08:11Z,';
const final = 'yes,2026-11-01T00:15:05Z,';
const fill = common + 'closed,,' + check + '0.52,0.1,' + final + '2.3';
const miss = common + 'missed,above cap,' + check + ',,' + final;
const csv = [header, 'original,' + fill, 'cap,' + miss, 'timed,' + fill].join('\n') + '\n';
const zero = { signals: 0, waiting: 0, missed: 0, open: 0, closed: 0, correct: 0, wins: 0, losses: 0, net: null, avg_net: null };
const win = { ...zero, signals: 1, closed: 1, correct: 1, wins: 1, net: 2.3, avg_net: 2.3 };
const status = {
  phase: 'Observing', start: '2026-11-01T00:00:00Z', end: '2026-11-08T00:00:00Z', updated: '2026-11-01T00:16:00Z',
  completed: 1, missing: 0, limited: 1, last_sample: '2026-11-01T00:15:50Z',
  strategies: { original: win, timed: win, cap: { ...zero, signals: 1, missed: 1 } },
};
const json = JSON.stringify(status);
const now = Date.parse(status.updated);

test('the market final on a missed cap is visible and never counted as a fill', () => {
  const run = parseExperiment(json, csv, now);
  assert.equal(run.summary.original.net, 2.3);
  assert.equal(run.trades[1].outcome, 'yes');
  assert.equal(run.trades[1].reason, 'above cap');
  assert.equal(run.summary.cap.net, null);
  assert.equal(run.summary.cap.correct, 0);
  assert.equal(run.summary.cap.missed, 1);
});

test('empty, waiting and checking exports do not manufacture outcomes', () => {
  const empty = { ...status, strategies: { original: zero, timed: zero, cap: zero } };
  assert.equal(parseExperiment(JSON.stringify(empty), header, now).trades.length, 0);
  const pending = { ...zero, signals: 1, waiting: 1 };
  const active = { ...status, completed: 0, limited: 0, updated: '2026-11-01T00:08:11Z',
    last_sample: '2026-11-01T00:08:10Z', strategies: { original: pending, timed: pending, cap: pending } };
  for (const state of ['waiting,,', 'checking,,2026-11-01T00:08:10Z']) {
    const lines = ['original', 'timed', 'cap'].map(a => a + ',' + common + state + ',,,,,,');
    const run = parseExperiment(JSON.stringify(active), [header, ...lines].join('\r\n'), now);
    assert.equal(run.summary.timed.waiting, 1);
    assert.equal(run.trades[0].status, 'waiting');
    assert.equal(run.summary.original.net, null);
  }
});

test('rejects mixed generations, invalid math, inconsistent signals, settlements and timestamps', () => {
  for (const bad of [csv + 'original,' + fill, csv.replace('ticker', 'market'), csv.replace('TEST', 'OTHER'),
    csv.replace('60000', '61000'),
    csv.replace('0.52', '0.42'), csv.replace('0.1,yes', '0.2,yes'), csv.replace('0.5,missed', '0.6,missed'),
    csv.replace('above cap', '<script>'), csv.replace('00:15:05', '00:12:01'), csv.replace('00:08:11', '00:08:20'),
    csv.replace('0.5,closed', 'NaN,closed'), csv.replace('00:08:00', '00:10:00'), csv.replace('2.3', '2.31'),
    csv.replace('cap,' + miss, 'cap,' + fill), csv.replace('timed,' + fill, '')]) {
    assert.throws(() => parseExperiment(json, bad, now));
  }
  for (const bad of [{ phase: 'Complete' }, { unknown: 'value' }, { missing: 1 }, { completed: 0 }, { last_sample: null },
    { start: status.end }, { phase: 'secret' }, { strategies: { ...status.strategies, timed: { ...win, net: 1 } } }]) {
    assert.throws(() => parseExperiment(JSON.stringify({ ...status, ...bad }), csv, now));
  }
  assert.throws(() => parseExperiment(json, csv, now - 10000));
});

test('selection fails closed for offline, isolated roots, links, oversized files and ambiguous discovery', async t => {
  const root = await mkdtemp(join(tmpdir(), 'btc-experiment-'));
  t.after(() => rm(root, { recursive: true, force: true }));
  const dir = join(root, 'forward-20261101-test');
  for (const env of [{ BTC15_OFFLINE: '1', BTC15_EXPERIMENT_DIR: dir }, { BTC15_EXPERIMENT_DIR: '0' },
    { BTC15_PAPER_TRACKER: '0' }, { BTC15_PAPER_DIR: dir }, { KXBTC15M_OUTPUT_DIR: dir },
    { BTC_KALSHI_LOCAL_ROOT: dir }, { BTC_KALSHI_REMOTE_ROOT: dir }]) {
    assert.equal(experimentReader(env), undefined);
  }
  const read = experimentReader({}, () => now, root)!;
  await assert.rejects(read());
  await mkdir(dir);
  const file = join(dir, 'trades.csv');
  await writeFile(join(dir, 'status.json'), json);
  await writeFile(file, csv);
  assert.equal((await read()).trades.length, 3);
  await mkdir(join(root, 'forward-20261102-test'));
  await assert.rejects(read(), AmbiguousRun);
  const selected = experimentReader({ BTC15_EXPERIMENT_DIR: dir }, () => now, root)!;
  assert.equal((await selected()).trades.length, 3);
  await symlink(dir, join(root, 'alias'));
  await assert.rejects(experimentReader({ BTC15_EXPERIMENT_DIR: join(root, 'alias') })!());
  await writeFile(file, csv.padEnd(1048577));
  await assert.rejects(selected());
  await rm(file);
  const outside = join(root, 'outside');
  await writeFile(outside, csv);
  await symlink(outside, file);
  await assert.rejects(selected());
  await rm(file);
  await link(outside, file);
  await assert.rejects(selected());
});

test('only local GET can read the experiment without a current report or tracker', async t => {
  const app = express();
  const server = app.listen(0, '127.0.0.1');
  t.after(() => { server.close(); });
  await once(server, 'listening');
  const addr = server.address();
  assert.ok(addr && typeof addr !== 'string');
  app.use(loopbackGuard(addr.port));
  let failure: Error | undefined;
  app.use('/api/bridge', collectorRouter([], () => now, undefined, async () => { throw Error(); }, undefined, async () => {
    if (failure) throw failure;
    return parseExperiment(json, csv, now);
  }));
  const get = (path: string, options?: RequestInit) => fetch('http://127.0.0.1:' + addr.port + '/api/bridge/' + path, options);
  const enabled = process.env.BTC15_OFFLINE !== '1';
  assert.equal((await (await get('status')).json()).allowedEndpoints.includes('/experiment'), enabled);
  const response = await get('experiment');
  assert.equal(response.headers.get('cache-control'), 'no-store');
  assert.equal(response.status, enabled ? 200 : 404);
  assert.equal((await get('experiment', { method: 'POST' })).status, 405);
  assert.equal((await get('experiment?path=file')).status, 400);
  assert.equal((await get('experiment', { headers: { origin: 'https://elsewhere.invalid' } })).status, 403);
  if (!enabled) return;
  assert.equal((await response.json()).summary.timed.wins, 1);
  failure = new Error('/private/path');
  const error = await get('experiment');
  assert.equal(error.status, 503);
  assert.doesNotMatch(await error.text(), /private/);
  failure = new AmbiguousRun();
  assert.equal((await get('experiment')).status, 409);
});
