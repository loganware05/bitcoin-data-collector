import { clockReader } from './clock.ts';
import { researchReader } from './research.ts';
import { AmbiguousRun, type ExperimentReader } from './experiment.ts';
import type { PaperTracker } from './paperTracker.ts';
import { createMarketReader } from './market.ts';
import express from 'express';
import { createArchive, readJson } from './archive.ts';
import { readdir, stat } from 'node:fs/promises';
import { homedir } from 'node:os';
import { join } from 'node:path';
import { getWindowBoundsMs } from '../src/domain/clock.ts';
import { MAX_IMPORT_BYTES, monitorReports } from '../src/domain/evidence.ts';
import type { MarketSnapshot, RawDecisionReport } from '../src/domain/types.ts';
import { createRateLimiter } from './readOnlyProxy.ts';

export function tickDirectories(env: NodeJS.ProcessEnv): string[] {
  if (env.KXBTC15M_OUTPUT_DIR) return [env.KXBTC15M_OUTPUT_DIR];
  return [...new Set([
    env.BTC_KALSHI_REMOTE_ROOT || '/Volumes/Verdant_AI/btc_kalshi',
    env.BTC_KALSHI_LOCAL_ROOT || join(homedir(), '.local/share/verdant-btc-kalshi'),
  ])].map(root => join(root, 'live_outputs', 'kxbtc15m'));
}

export function tickName(ms: number): string {
  return 'kxbtc15m_tick_' + new Date(ms).toISOString().slice(0, 19).replace(/[-:]/g, '') + 'Z.json';
}

// Monitor files are append-only, named by the second the request started.
// Seed once, then probe only new seconds plus an overlap for slow writes.
class TickDirectory {
  private lastScan = 0;
  private identity = '';
  private cache = new Map<string, RawDecisionReport[]>();

  constructor(private root: string) {}

  async read(now: number): Promise<RawDecisionReport[]> {
    try {
      const info = await stat(this.root);
      const identity = info.dev + ':' + info.ino;
      const start = getWindowBoundsMs(now).openMs - 30_000;
      const first = tickName(start);
      const last = tickName(now);
      let names: string[] = [];
      if (identity !== this.identity || now < this.lastScan || now - this.lastScan > 60_000) {
        this.cache.clear();
        names = (await readdir(this.root)).filter(name =>
          name >= first && name <= last && /^kxbtc15m_tick_\d{8}T\d{6}Z\.json$/.test(name)
        ).sort().slice(-200);
      } else {
        for (let ms = Math.max(start, Math.floor(this.lastScan / 1000) * 1000 - 15_000); ms <= now; ms += 1000) {
          names.push(tickName(ms));
        }
      }
      for (const name of this.cache.keys()) if (name < first) this.cache.delete(name);
      for (const name of names) {
        if (this.cache.has(name)) continue;
        try {
          const rows = monitorReports(await readJson(join(this.root, name)), now);
          if (rows) this.cache.set(name, rows);
        } catch {
          // Missing seconds, symlinks and partial writes carry no evidence.
        }
      }
      this.identity = identity;
      this.lastScan = now;
      return Array.from(this.cache.values()).flat();
    } catch {
      this.identity = '';
      this.cache.clear();
      return [];
    }
  }
}

export function activeReports(rows: RawDecisionReport[], now: number): RawDecisionReport[] {
  const unique = new Map<number, RawDecisionReport>();
  let ticker: string | undefined;
  for (const row of rows) {
    const ts = Date.parse(row.timestamp);
    if (ts > now || now < Date.parse(row.open_time_utc) || now >= Date.parse(row.close_time_utc)) continue;
    if (ticker && ticker !== row.contract_ticker) throw new Error('Ambiguous contract');
    ticker = row.contract_ticker;
    const existing = unique.get(ts);
    if (existing && JSON.stringify(existing) !== JSON.stringify(row)) throw new Error('Conflicting copies');
    unique.set(ts, row);
  }
  return [...unique.values()].sort((a, b) => Date.parse(a.timestamp) - Date.parse(b.timestamp)).slice(-200);
}

export function createReportReader(roots: string[], clock = Date.now) {
  const directories = roots.map(root => new TickDirectory(root));
  let pending: Promise<RawDecisionReport[][]> | undefined;
  return async () => {
    pending ??= Promise.all(directories.map(dir => dir.read(clock())))
      .finally(() => { pending = undefined; });
    return activeReports((await pending).flat(), clock());
  };
}

export function collectorRouter(roots: string[], clock = Date.now, market = createMarketReader(clock),
                                reports = createReportReader(roots, clock), tracker?: () => PaperTracker | null,
                                experiment?: ExperimentReader) {
  const router = express.Router();
  const limiter = createRateLimiter({ windowMs: 60_000, maxRequests: 120 });
  let observed: MarketSnapshot | null = null;
  const archive = createArchive(roots, clock);
  const paths = ['/archive', '/decision/latest', '/history', '/health'];
  const offline = process.env.BTC15_OFFLINE === '1';
  const researchClock = clockReader(process.env, clock);
  if (researchClock) paths.push('/research-clock');
  const research = researchReader(process.env, clock);
  if (research) paths.push('/research');
  if (!offline) paths.push('/market');
  if (tracker) paths.push('/paper');
  if (experiment && !offline) paths.push('/experiment');
  router.use(async (req, res) => {
    res.set('Cache-Control', 'no-store');
    if (req.method !== 'GET') return res.sendStatus(405);
    if (!limiter.allow('local')) return res.sendStatus(429);
    if (req.url !== req.path) return res.sendStatus(400);
    if (req.path === '/status') return res.json({
      localCollector: true, marketFeeds: !offline, configured: true, enabled: true, sharedPreviewBlocked: false,
      reason: 'Reading local KXBTC15M paper reports. No credentials required.',
      allowedEndpoints: paths, configuredOriginHost: null,
    });
    try {
      if (req.path === '/archive') return res.json(await archive());
      const selection = /^\/archive\/(\d{13})$/.exec(req.path);
      if (selection) {
        const window = await archive(Number(selection[1]));
        if (!window) return res.sendStatus(404);
        const payload = JSON.stringify(window);
        if (Buffer.byteLength(payload) > MAX_IMPORT_BYTES) return res.sendStatus(413);
        return res.type('json').send(payload);
      }
      if (!paths.includes(req.path)) return res.sendStatus(404);
      if (req.path === '/research-clock' && researchClock) {
        try { return res.json(await researchClock()); }
        catch { return res.sendStatus(503); }
      }
      if (req.path === '/research' && research) {
        try { return res.json(await research()); }
        catch { return res.status(503).json({ error: 'Research unavailable.' }); }
      }
      if (req.path === '/experiment' && experiment) {
        try {
          return res.json(await experiment());
        } catch (error) {
          if (error instanceof AmbiguousRun) return res.status(409).json({ error: 'Select an experiment on the server.' });
          return res.status(503).json({ error: 'Experiment unavailable.' });
        }
      }
      if (req.path === '/paper') {
        const paper = tracker?.();
        if (!paper) return res.sendStatus(503);
        return res.json(paper.snapshot());
      }
      const rows = await reports();
      const latest = rows.at(-1);
      if (!latest || observed?.ticker !== latest.contract_ticker ||
          clock() - observed.receivedAt > 20_000) observed = null;
      if (req.path === '/health') return res.json({
        status: latest ? 'available' : 'waiting',
        decision_timestamp_utc: latest?.timestamp ?? null,
        candles_timestamp_utc: observed?.candles?.at(-1)?.time_utc ?? null,
        trades_timestamp_utc: observed?.contracts?.[0]?.timestamp ?? null,
        spot_timestamp_utc: observed?.spot?.[0]?.timestamp ?? null,
        book_received_utc: observed?.book ? new Date(observed.book.receivedAt).toISOString() : null,
      });
      if (!latest) return res.status(503).json({ error: 'Waiting for a valid paper report in the current window.' });
      if (req.path === '/market') {
        observed = await market(latest);
        if (!observed) return res.sendStatus(503);
        return res.json(observed);
      }
      const payload = JSON.stringify(req.path === '/history' ? { decisions: rows } : latest);
      if (Buffer.byteLength(payload) > 2 * 1024 * 1024) return res.sendStatus(413);
      return res.type('json').send(payload);
    } catch {
      return res.status(409).json({ error: 'Conflicting monitor reports. Directional calls paused.' });
    }
  });
  return router;
}

export function loopbackGuard(port: number): express.RequestHandler {
  const hosts = new Set(['127.0.0.1:' + port, 'localhost:' + port]);
  return (req, res, next) => {
    const host = req.get('host');
    const origin = req.get('origin');
    const site = req.get('sec-fetch-site');
    if (!host || !hosts.has(host) || (origin && origin !== 'http://' + host) ||
        (site && site !== 'none' && site !== 'same-origin')) {
      res.sendStatus(403);
      return;
    }
    res.set({
      'Content-Security-Policy': "default-src 'self'; style-src 'self' 'unsafe-inline'; img-src 'self' data:; frame-ancestors 'none'; object-src 'none'; base-uri 'none'",
      'Cross-Origin-Resource-Policy': 'same-origin',
      'X-Content-Type-Options': 'nosniff',
    });
    next();
  };
}
