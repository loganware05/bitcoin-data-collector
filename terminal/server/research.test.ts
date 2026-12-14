import assert from 'node:assert/strict';
import test from 'node:test';
import { once } from 'node:events';
import { mkdtemp, rm, symlink, writeFile } from 'node:fs/promises';
import { join } from 'node:path';
import { tmpdir } from 'node:os';
import express from 'express';
import { collectorRouter } from './collector.ts';
import { researchReader } from './research.ts';
import { demoResearch, parseResearch, visibleResearch } from '../src/domain/research.ts';
import { OPENING_FIXTURE_REPORT as active } from '../src/providers/demo.ts';

const clock = Date.parse(active.timestamp);
function sample(offset = 0) {
  const at = new Date(clock + offset).toISOString();
  return {
    mode: 'observation',
    version: 'btc15-indicators-v1',
    run_id: 'private',
    current: {
      at,
      ticker: active.contract_ticker,
      target_usd: String(active.target_price),
      open_time: active.open_time_utc,
      close_time: active.close_time_utc,
      index_usd: 94352,
      index_source: at,
      index_received: at,
      book_source: at,
      book_received: at,
      spread: 0.02,
      probability: 0.61,
      midpoint: 0.58,
    },
    gap60: { valid: true, value: 6, at },
  };
}
const comparison = {
  available_at: active.timestamp,
  model: 'A-v1',
  minutes: '1–5',
  basis: 'pending',
  contracts: 4,
  net: 22,
  brier: 0.5,
};
const bundle = {
  schema: 'btc15.research.v1',
  source: 'journal',
  observations: [sample(1000), sample(), sample(-1000)],
  comparisons: [comparison],
};
test('sorts reports and gates observations and outcomes at every replay clock', () => {
  const parsed = parseResearch(bundle);
  assert.deepEqual(
    parsed.samples.map((p) => p.at),
    [clock - 1000, clock, clock + 1000],
  );
  assert.equal(visibleResearch(parsed, active, clock).samples.length, 2);
  const past = visibleResearch(parsed, active, clock - 500);
  assert.equal(past.samples.length, 1);
  assert.equal(past.comparisons.length, 0);
  assert.equal(parsed.comparisons[0].net, null);
  assert.equal(parsed.comparisons[0].brier, null);
  assert.equal(visibleResearch(parsed, active, Date.parse(active.close_time_utc)).samples.length, 0);
  assert.equal(visibleResearch(parsed, { ...active, target_price: 1 }, clock).samples.length, 0);
  assert.equal(
    visibleResearch(parsed, { ...active, contract_ticker: 'KXBTC15M-NEW' }, clock).samples.length,
    0,
  );
  assert.equal(demoResearch([active]).synthetic, true);
  assert.throws(() => parseResearch({ ...bundle, observations: [sample(), sample()] }));
});
test('rejects invalid, stale, one-sided and future inputs without echoing private strings', () => {
  for (const change of [
    { error: 'one_sided_book' },
    { error: '/private/key' },
    { book_source: sample(-31000).current.at },
    { index_received: sample(1).current.at },
    { midpoint: 1.3 },
    { spread: 0 },
  ]) {
    const row = sample();
    const result = parseResearch({
      ...bundle,
      observations: [{ ...row, current: { ...row.current, ...change } }],
    });
    assert.equal(result.samples[0].gap.value, null);
    assert(!JSON.stringify(result).includes('private'));
  }
  assert.equal(parseResearch({ ...bundle, observations: [] }).samples.length, 0);
});
test('file reader enforces the clock, size and fixed selection, without paths or symlinks', async () => {
  const dir = await mkdtemp(join(tmpdir(), 'research-'));
  try {
    const file = join(dir, 'report.json');
    const env = { BTC15_RESEARCH: '1', BTC15_RESEARCH_FILE: file };
    const read = researchReader(env, () => clock)!;
    await writeFile(file, JSON.stringify({ ...bundle, secret: dir }));
    const safe = await read();
    assert.equal(safe.samples.length, 2);
    assert(!JSON.stringify(safe).includes(dir));
    await symlink(file, file + '.link');
    await assert.rejects(researchReader({ ...env, BTC15_RESEARCH_FILE: file + '.link' })!());
    await writeFile(file, 'x'.repeat(4194305));
    await assert.rejects(read());
  } finally {
    await rm(dir, { recursive: true, force: true });
  }
});
test('disabled by default and loopback route allows only fixed GET', async () => {
  const prior = process.env.BTC15_RESEARCH;
  try {
    for (const enabled of [false, true]) {
      process.env.BTC15_RESEARCH = enabled ? '1' : '0';
      const server = express().use(collectorRouter([])).listen(0, '127.0.0.1');
      try {
        await once(server, 'listening');
        const address = server.address();
        assert(address && typeof address !== 'string');
        const base = 'http://127.0.0.1:' + address.port;
        const status = await (await fetch(base + '/status')).json();
        assert.equal(status.allowedEndpoints.includes('/research'), enabled);
        assert.equal((await fetch(base + '/research')).status, enabled ? 200 : 404);
        assert.equal((await fetch(base + '/research?path=other')).status, 400);
        assert.equal((await fetch(base + '/research', { method: 'POST' })).status, 405);
      } finally {
        server.close();
      }
    }
  } finally {
    if (prior === undefined) delete process.env.BTC15_RESEARCH;
    else process.env.BTC15_RESEARCH = prior;
  }
});

test('a mixed run is rejected and future auxiliary fields stay hidden', () => {
  const row = sample();
  assert.throws(() =>
    parseResearch({ ...bundle, observations: [row, { ...sample(1000), run_id: 'different' }] }),
  );
  const future = { at: sample(1000).current.at, valid: true, value: 1, observed: 4, scheduled: 5 };
  const context_v1 = { closing: future, liquidity: { ...future, yes: { five_ask: 0.51 } } };
  const point = parseResearch({ ...bundle, observations: [{ ...row, context_v1 }] }).samples[0];
  assert.equal(point.observed, null);
  assert.equal(point.closing.value, null);
  assert.equal(point.yesAsk, null);
});
