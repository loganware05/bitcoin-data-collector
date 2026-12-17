import assert from 'node:assert/strict';
import test from 'node:test';
import { mkdtemp, mkdir, realpath, rm, symlink, writeFile, unlink } from 'node:fs/promises';
import { tmpdir } from 'node:os';
import { join } from 'node:path';
import { clockReader } from './clock.ts';

test('clock is optional, private, time bounded and requires an advancing heartbeat', async t => {
  const root = await realpath(await mkdtemp(join(tmpdir(), 'clock-')));
  t.after(() => rm(root, { recursive: true, force: true }));
  const run = 'c'.repeat(32), env = { BTC15_CLOCK_ROOT: root, BTC15_CLOCK_RUN: run };
  await mkdir(join(root, run));
  const file = join(root, run, 'status.json');
  let now = Date.now();
  const stamp = (age = 0) => new Date(now-age).toISOString();
  const send = (patch = {}) => writeFile(file, JSON.stringify({
    version: 1, run, updated: stamp(), last_success: stamp(15000), state: 'Healthy',
    recorder: 'Recording', heartbeat_age: 0, failure: null, spread: .02, accepted: 2, retry_s: 165, ...patch,
  }));
  assert.equal(clockReader({}), null);
  assert.equal(clockReader({ ...env, BTC15_OFFLINE: '1' }), null);
  assert.equal(clockReader({ ...env, BTC15_CLOCK_RUN: '../' }), null);
  const read = clockReader(env, () => now)!;
  await send();
  assert.equal((await read()).state, 'Checking');
  now += 10000;
  assert.equal((await read()).state, 'Checking');
  await send();
  const healthy = await read();
  assert.equal(healthy.state, 'Healthy');
  assert.ok(!JSON.stringify(healthy).includes(run));
  for (const patch of [{ run: 'wrong' }, { updated: stamp(-1) }, { spread: .04 }, { accepted: 1 },
    { failure: 'private' }, { heartbeat_age: 31 }, { last_success: stamp(901000) }]) {
    await send(patch); await assert.rejects(read);
  }
  await send({ state: 'Degraded', accepted: 1, failure: 'insufficient', spread: null });
  assert.equal((await read()).state, 'Degraded');
  now += 30000;
  await assert.rejects(read);
  await writeFile(file, 'x'.repeat(4097));
  await assert.rejects(read);
  await unlink(file);
  await writeFile(join(root, 'other'), '{}');
  await symlink(join(root, 'other'), file);
  await assert.rejects(read);
});
