import { constants } from 'node:fs';
import { lstat, open, readdir, realpath } from 'node:fs/promises';
import { homedir } from 'node:os';
import { isAbsolute, join, resolve } from 'node:path';
import { setTimeout as delay } from 'node:timers/promises';
import { arms, phases, summarize, windowMs, type Arm, type Experiment, type ExperimentTrade } from '../src/domain/experiment.ts';

export type ExperimentReader = () => Promise<Experiment>;
export class AmbiguousRun extends Error {}

function check(value: unknown): asserts value {
  if (!value) throw new Error('Invalid experiment export');
}

function utc(value: unknown): number {
  check(typeof value === 'string' && /^\d{4}-\d\d-\d\dT\d\d:\d\d:\d\dZ$/.test(value));
  const ms = Date.parse(value);
  check(Number.isFinite(ms) && new Date(ms).toISOString().replace('.000Z', 'Z') === value);
  return ms;
}

function decimal(value: string): number {
  check(/^-?\d+(\.\d+)?([eE][+-]?\d+)?$/.test(value) && Number.isFinite(Number(value)));
  return Number(value);
}

function close(a: unknown, b: number | null) {
  return b === null ? a === null : typeof a === 'number' && Math.abs(a - b) < 1e-7;
}

const markets = 672;
const contracts = 5;
const entryFee = 0.10;
const header = 'arm,ticker,o,strike,signal,side,ask,status,reason,decision,received,price,fee,outcome,settled,net';
const reasons = new Set(['above cap', 'insufficient size', 'stale book', 'invalid book', 'sample gap',
  'too late', 'no timely sample', 'interrupted request', 'book unavailable']);

function trade(line: string, start: number, end: number, updated: number, lastSample: number) {
  // The worker only emits single-line scalar fields, never quoted or free-form cells.
  const fields = line.split(',');
  check(fields.length === 16);
  const [arm, ticker, o, strike, at, side, quote, state, reason, decision, received, fill, fee, outcome, settled, net] = fields;
  const status = state === 'checking' ? 'waiting' : state;
  check(arm === 'original' || arm === 'timed' || arm === 'cap');
  check(status === 'waiting' || status === 'missed' || status === 'open' || status === 'closed');
  check(side === 'yes' || side === 'no');
  const strikeValue = decimal(strike);
  check(/^KXBTC15M-[0-9A-Z.-]{1,48}$/.test(ticker) && strikeValue > 0);
  const open = utc(o), signal = utc(at), ask = decimal(quote);
  const left = open + windowMs - signal;
  check(open % windowMs === 0 && start <= open && open < end && open <= signal && signal <= updated);
  check(left >= 90_000 && (arm !== 'timed' || (left >= 180_000 && left <= 481_000)));
  check(signal <= lastSample && ask > 0 && ask <= 1);
  check(reason !== 'above cap' || arm === 'cap');
  check(status === 'missed' ? reasons.has(reason) : !reason);
  const entry = decision ? utc(decision) : null;
  const seen = received ? utc(received) : null;
  if (entry !== null) check(entry >= signal && entry < open + windowMs && entry <= lastSample);
  if (seen !== null) check(entry !== null && seen >= entry && seen <= updated);
  if (state === 'waiting') check(entry === null);
  if (state === 'checking') check(entry !== null && seen === null);
  const filled = status === 'open' || status === 'closed';
  const price = filled ? decimal(fill) : null;
  if (filled) {
    check(entry !== null && seen !== null && entry - signal <= 30_000 && seen - entry <= 5_000);
    check(open + windowMs - seen >= 60_000 && price! > 0 && price! < 1 && decimal(fee) === entryFee);
    check(arm !== 'cap' || price! <= ask);
  } else check(!fill && !fee);
  const common = { arm, ticker, open, signal, side, ask, status, reason, price, fee: filled ? entryFee : null,
    strike: strikeValue } as const;
  // The worker joins the market final onto every attempt, including a missed cap.
  if (status !== 'closed' && !(status === 'missed' && settled)) {
    check(!outcome && !settled && !net);
    return { ...common, outcome: null, settled: null, net: null };
  }
  check(outcome === 'yes' || outcome === 'no');
  const settledMs = utc(settled);
  check(settledMs >= open + windowMs && settledMs <= updated);
  if (status === 'missed') {
    check(!net);
    return { ...common, outcome, settled: settledMs, net: null } as const;
  }
  const pnl = decimal(net);
  check(close(pnl, contracts * (Number(side === outcome) - price!) - entryFee));
  return { ...common, outcome, settled: settledMs, net: pnl } as const;
}

export function parseExperiment(json: string, csv: string, now: number): Experiment {
  const data = JSON.parse(json);
  check(Object.keys(data).length === 9);
  const { phase, completed, missing, limited, strategies } = data;
  const start = utc(data.start), end = utc(data.end), updated = utc(data.updated);
  const lastSample = data.last_sample === null ? null : utc(data.last_sample);
  check(phases.includes(phase) && start % windowMs === 0 && end - start === markets * windowMs && updated <= now + 5000);
  check([completed, missing, limited].every(n => Number.isInteger(n) && n >= 0));
  check(missing + limited <= completed && completed === Math.min(markets, Math.max(0, Math.floor((updated - start) / windowMs))));
  check(lastSample === null || (lastSample >= start && lastSample < end && lastSample <= updated));
  check(Object.keys(strategies).length === arms.length);
  const lines = csv.trimEnd().split(/\r?\n/);
  check(lines.shift() === header && lines.length <= markets * arms.length);
  const windows = new Map<number, Map<Arm, ExperimentTrade & { strike: number }>>();
  const tickers = new Map<string, number>();
  const trades = lines.map(line => {
    check(lastSample !== null);
    const t = trade(line, start, end, updated, lastSample);
    const entries = windows.get(t.open) ?? new Map<Arm, typeof t>();
    check(!entries.has(t.arm) && (!tickers.has(t.ticker) || tickers.get(t.ticker) === t.open));
    for (const other of entries.values()) {
      check(t.ticker === other.ticker && t.strike === other.strike);
      check(t.outcome === other.outcome && t.settled === other.settled);
    }
    entries.set(t.arm, t);
    windows.set(t.open, entries);
    tickers.set(t.ticker, t.open);
    const { strike, ...position } = t;
    return position;
  });
  for (const entries of windows.values()) {
    const a = entries.get('original'), b = entries.get('cap');
    check(a && b && a.signal === b.signal && a.side === b.side && a.ask === b.ask);
    if (a.outcome) check([...entries.values()].some(t => t.status === 'closed'));
    const timed = entries.get('timed');
    if (timed) check(timed.signal >= a.signal);
    if (b.price !== null) check(a.price === b.price && a.status === b.status);
    if (a.price !== null && b.price === null) check(b.reason === 'above cap');
  }
  const observed = [...windows.keys()].filter(o => o + windowMs <= updated).length;
  check(missing + observed <= completed);
  if (phase === 'Armed') check(updated <= start && !trades.length);
  if (phase === 'Observing') check(updated >= start && updated < end);
  if (phase === 'Complete' || phase === 'Closed with pending outcomes' || phase === 'Awaiting settlement') {
    check(updated >= end && trades.some(t => t.status === 'open') === (phase !== 'Complete'));
  }
  const summary = {} as Experiment['summary'];
  for (const arm of arms) {
    const counts = summarize(trades.filter(t => t.arm === arm));
    check(Object.keys(strategies[arm]).length === Object.keys(counts).length + 1);
    for (const [key, value] of Object.entries(counts)) {
      const reported = strategies[arm][key];
      check(key === 'net' ? close(reported, value) : reported === value);
    }
    check(close(strategies[arm].avg_net, counts.closed ? counts.net! / counts.closed : null));
    summary[arm] = counts;
  }
  return { phase, updated, start, end, lastSample, completed, missing, limited, trades, summary };
}

async function readExport(dir: string, file: 'status.json' | 'trades.csv') {
  const handle = await open(join(dir, file), constants.O_RDONLY | constants.O_NOFOLLOW | constants.O_NONBLOCK);
  try {
    const info = await handle.stat();
    check(info.isFile() && info.nlink === 1 && info.size > 0 && info.size <= (file === 'status.json' ? 16384 : 1048576));
    const buf = Buffer.alloc(info.size);
    check((await handle.read(buf)).bytesRead === buf.length);
    return buf.toString('utf8');
  } finally {
    await handle.close();
  }
}

async function discover(root: string) {
  check((await lstat(root)).isDirectory());
  const names = (await readdir(root, { withFileTypes: true }))
    .filter(entry => entry.isDirectory() && /^forward-\d{8}-[\w-]+$/.test(entry.name));
  if (names.length > 1) throw new AmbiguousRun();
  check(names.length === 1);
  return join(root, names[0].name);
}

export function experimentReader(env: NodeJS.ProcessEnv, clock = Date.now,
  root = join(homedir(), '.local/share/btc15-research')): ExperimentReader | undefined {
  if (env.BTC15_OFFLINE === '1' || env.BTC15_EXPERIMENT_DIR === '0') return;
  const dir = env.BTC15_EXPERIMENT_DIR;
  if (!dir && (env.BTC15_PAPER_TRACKER === '0' || env.BTC15_PAPER_DIR || env.KXBTC15M_OUTPUT_DIR ||
      env.BTC_KALSHI_REMOTE_ROOT || env.BTC_KALSHI_LOCAL_ROOT)) return;
  return async () => {
    const selected = dir || await discover(root);
    check(isAbsolute(selected) && (await lstat(resolve(selected))).isDirectory());
    const path = await realpath(selected);
    // The worker replaces the trade export first and the summary last.
    for (let attempt = 0; ; attempt++) {
      try {
        const before = await readExport(path, 'status.json');
        const csv = await readExport(path, 'trades.csv');
        check(before === await readExport(path, 'status.json'));
        return parseExperiment(before, csv, clock());
      } catch (error) {
        if (attempt) throw error;
        await delay(50);
      }
    }
  };
}
