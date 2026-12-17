import { constants } from 'node:fs';
import { open, realpath } from 'node:fs/promises';
import { isAbsolute, join } from 'node:path';

const failures = new Map([
  ['insufficient', 'Too few trusted sources'], ['disagreement', 'Sources disagree'],
  ['expired', 'Clock check expired'], ['regression', 'Time moved backward'],
  ['discontinuity', 'Clock jump or long pause'], ['guard', 'Operator stopped'],
  ['evidence', 'Audit write failed'],
]);
const states = ['Checking', 'Healthy', 'Degraded', 'Paused', 'Ended'];
const seconds = (n: unknown): n is number => typeof n === 'number' && Number.isFinite(n) && n >= 0;
function instant(value: unknown) {
  if (typeof value !== 'string' || !/^\d{4}-\d\d-\d\dT\d\d:\d\d:\d\d(\.\d{1,6})?(Z|\+00:00)$/.test(value)) return NaN;
  return Date.parse(value);
}

export function clockReader(env: NodeJS.ProcessEnv, now = Date.now) {
  const root = env.BTC15_CLOCK_ROOT, run = env.BTC15_CLOCK_RUN;
  if (env.BTC15_OFFLINE === '1' || !root || !isAbsolute(root) || !run || !/^[a-f0-9]{32}$/.test(run)) return null;
  const file = join(root, run, 'status.json');
  let lastBeat = -Infinity, advanced = false, lastUpdate = -Infinity;
  return async () => {
    if (await realpath(file) !== file) throw Error();
    const handle = await open(file, constants.O_RDONLY | constants.O_NOFOLLOW | constants.O_NONBLOCK);
    try {
      const info = await handle.stat();
      if (!info.isFile() || info.nlink !== 1 || info.size > 4096 || !info.size) throw Error();
      const buffer = Buffer.alloc(info.size + 1);
      const { bytesRead } = await handle.read(buffer);
      if (bytesRead !== info.size) throw Error();
      const d = JSON.parse(buffer.toString('utf8', 0, bytesRead));
      const updated = instant(d.updated), current = now(), age = current - updated;
      const success = instant(d.last_success);
      if (d.version !== 1 || d.run !== run || !states.includes(d.state) || !Number.isFinite(age)
        || age < 0 || age >= 30000 || updated < lastUpdate
        || !Number.isInteger(d.accepted) || d.accepted < 0 || d.accepted > 3
        || (d.failure !== null && !failures.has(d.failure))
        || (d.retry_s !== null && (!seconds(d.retry_s) || d.retry_s > 180))
        || (d.spread !== null && !seconds(d.spread))
        || (d.heartbeat_age !== null && !seconds(d.heartbeat_age))
        || (d.last_success !== null && (!Number.isFinite(success) || success > updated))) throw Error();
      const recording = ['Healthy','Degraded'].includes(d.state);
      if (d.recorder !== (recording ? 'Recording' : d.state)) throw Error();
      let validMs = 30000 - age;
      if (recording) {
        if (d.heartbeat_age === null || !Number.isFinite(success) ||
            (d.state === 'Healthy' && (d.accepted < 2 || d.spread === null || d.spread >= .04)) ||
            (d.state === 'Degraded' && !d.failure)) throw Error();
        const beat = updated - d.heartbeat_age * 1000;
        validMs = Math.min(validMs, 30000 - (current - beat), 900000 - (current - success));
        if (validMs <= 0 || beat < lastBeat - 5) throw Error();
        if (lastBeat !== -Infinity && beat > lastBeat + 5) advanced = true;
        lastBeat = Math.max(beat, lastBeat);
      } else {
        advanced = false;
        lastBeat = -Infinity;
      }
      lastUpdate = updated;
      return {
        state: recording && !advanced ? 'Checking' : d.state, validMs,
        age: d.last_success === null ? null : (current - success) / 1000,
        sources: d.accepted, reason: d.state === 'Healthy' ? null : failures.get(d.failure) ?? null,
        retry: d.retry_s === null ? null : Math.max(0,d.retry_s-age/1000),
      };
    } finally { await handle.close(); }
  };
}
