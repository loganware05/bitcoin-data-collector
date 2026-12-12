import { constants } from 'node:fs';
import { lstat, open, readdir } from 'node:fs/promises';
import { join } from 'node:path';
import { monitorReports } from '../src/domain/evidence.ts';
import type { RawDecisionReport, TimedBook } from '../src/domain/types.ts';
import { bookFrom } from './market.ts';

export async function readJson(file: string): Promise<unknown> {
  const handle = await open(file, constants.O_RDONLY | constants.O_NOFOLLOW | constants.O_NONBLOCK);
  try {
    const info = await handle.stat();
    if (!info.isFile() || !info.size || info.size > 128 * 1024) return null;
    const bytes = Buffer.alloc(info.size);
    if ((await handle.read(bytes)).bytesRead !== bytes.length) return null;
    return JSON.parse(bytes.toString('utf8'));
  } finally {
    await handle.close();
  }
}

const period = 900_000;
type Entry = { root: string; name: string; started: number };
type Pair = { decision: RawDecisionReport; book: TimedBook };

async function catalog(roots: string[], now: number) {
  const windows = new Map<number, Entry[]>();
  for (const root of roots) {
    const dir = join(root, 'depth_v1');
    try {
      if (!(await lstat(dir)).isDirectory()) continue;
      for (const name of await readdir(dir)) {
        const match = /^kxbtc15m_tick_(\d{4})(\d\d)(\d\d)T(\d\d)(\d\d)(\d\d)Z\.json$/.exec(name);
        if (!match) continue;
        const [, y, m, d, h, min, s] = match;
        const started = Date.parse(y + '-' + m + '-' + d + 'T' + h + ':' + min + ':' + s + 'Z');
        if (!Number.isFinite(started)) continue;
        const start = Math.floor(started / period) * period;
        if (start + period > now) continue;
        const entries = windows.get(start) ?? [];
        if (entries.length <= 200) entries.push({ root, name, started });
        windows.set(start, entries);
      }
    } catch {
      // Either volume can be absent.
    }
  }
  return windows;
}

async function readPair({ root, name, started }: Entry, start: number): Promise<Pair | null> {
  try {
    const dir = join(root, 'depth_v1');
    if (!(await lstat(dir)).isDirectory()) return null;
    const data = await readJson(join(dir, name));
    if (!data || typeof data !== 'object' || !('version' in data) || data.version !== 1 ||
        !('decision_file' in data) || data.decision_file !== name ||
        !('samples' in data) || !Array.isArray(data.samples) || data.samples.length > 32) return null;
    const reports = monitorReports(await readJson(join(root, name)), start + period);
    if (!reports || reports.length !== 1) return null;
    const [decision] = reports;
    const ts = Date.parse(decision.timestamp);
    if (Date.parse(decision.open_time_utc) !== start || ts < started || ts - started > 30_000) return null;
    const matches = data.samples.filter(row => row?.contract_ticker === decision.contract_ticker &&
      row.timestamp === decision.timestamp && row.open_time_utc === decision.open_time_utc &&
      row.close_time_utc === decision.close_time_utc);
    if (matches.length !== 1) return null;
    const sample = matches[0];
    const receivedAt = Date.parse(sample.book_received);
    if (typeof sample.book_received !== 'string' || !/(Z|[+-]00:00)$/.test(sample.book_received) ||
        !(receivedAt >= ts && receivedAt - ts <= 30_000 && receivedAt < start + period)) return null;
    const book = bookFrom(sample.raw_book, receivedAt);
    return book && { decision, book: { ...book, ticker: decision.contract_ticker } };
  } catch {
    return null;
  }
}

async function loadWindow(entries: Entry[], start: number) {
  const unique = new Map<number, Pair>();
  let ticker: string | undefined;
  for (let i = 0; i < entries.length; i += 4) {
    const batch = await Promise.all(entries.slice(i, i + 4).map(entry => readPair(entry, start)));
    for (const pair of batch) {
      if (!pair) continue;
      const key = Date.parse(pair.decision.timestamp);
      const prior = unique.get(key);
      if ((ticker && ticker !== pair.book.ticker) || (prior && JSON.stringify(prior) !== JSON.stringify(pair))) {
        throw new Error('Conflicting archive');
      }
      ticker = pair.book.ticker;
      unique.set(key, pair);
    }
  }
  if (!unique.size) return null;
  const pairs = [...unique.values()].sort((a, b) => a.book.receivedAt - b.book.receivedAt);
  return {
    label: 'Local depth · ' + new Date(start).toISOString().slice(0, 16).replace('T', ' ') + ' UTC · ' + ticker,
    decisions: pairs.map(p => p.decision),
    books: pairs.map(p => p.book),
  };
}

export function createArchive(roots: string[], clock: () => number) {
  let index: ReturnType<typeof catalog> | undefined;
  let expires = 0;
  let active: { start: number; result: ReturnType<typeof loadWindow> } | undefined;
  return async (start?: number) => {
    const now = clock();
    if (!index || now >= expires) {
      index = catalog(roots, now);
      expires = now + 60_000;
    }
    const windows = await index;
    const keys = [...windows.keys()].filter(ms => ms + period <= now).sort((a, b) => b - a).slice(0, 500);
    if (start === undefined) return keys;
    const entries = windows.get(start);
    if (!keys.includes(start) || !entries || entries.length > 200) return null;
    if (active && active.start !== start) return null;
    active ??= { start, result: loadWindow(entries, start).finally(() => { active = undefined; }) };
    return active.result;
  };
}
