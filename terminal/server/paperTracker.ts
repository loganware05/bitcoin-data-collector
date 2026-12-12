import { lstatSync, mkdirSync } from 'node:fs';
import { homedir } from 'node:os';
import { join } from 'node:path';
import { DatabaseSync } from 'node:sqlite';
import { computeSessionPerformance } from '../src/domain/performance.ts';
import type { RawDecisionReport, WindowOutcomeRecord } from '../src/domain/types.ts';
import type { PaperAttempt, PaperPosition, PaperSnapshot } from '../src/domain/paper.ts';
import { bookFrom, KALSHI, publicJson } from './market.ts';
import { attempt, eligible, settle, validTicker } from './paperModel.ts';

export function paperDirectory(env: NodeJS.ProcessEnv) {
  if (env.BTC15_OFFLINE === '1' || env.BTC15_PAPER_TRACKER === '0') return null;
  if (env.BTC15_PAPER_DIR) return env.BTC15_PAPER_DIR;
  if (env.KXBTC15M_OUTPUT_DIR || env.BTC_KALSHI_REMOTE_ROOT || env.BTC_KALSHI_LOCAL_ROOT) return null;
  return join(homedir(), '.local/share/btc15-terminal/paper-v1');
}

export class PaperTracker {
  private db: DatabaseSync;
  private message = 'Starting paper tracker';
  private checkedMs: number | null = null;
  private busy = false;

  constructor(directory: string, private reports: () => Promise<RawDecisionReport[]>,
              private clock = Date.now, private request = fetch) {
    mkdirSync(directory, { recursive: true, mode: 0o700 });
    const dir = lstatSync(directory);
    const file = join(directory, 'tracker.sqlite');
    const info = lstatSync(file, { throwIfNoEntry: false });
    if (!dir.isDirectory() || (dir.mode & 0o077) || (process.getuid && dir.uid !== process.getuid()) ||
        (info && (!info.isFile() || info.nlink !== 1))) {
      throw new Error('Use a private directory for paper tracking');
    }
    this.db = new DatabaseSync(file);
    this.db.exec(`
      PRAGMA busy_timeout = 1500;
      CREATE TABLE IF NOT EXISTS attempts (
        ticker TEXT PRIMARY KEY, closeMs INTEGER UNIQUE NOT NULL,
        report TEXT NOT NULL, entry TEXT NOT NULL, quantity INTEGER NOT NULL,
        nextCheckMs INTEGER NOT NULL, settlement TEXT, recordedMs INTEGER, net REAL
      ) STRICT;
      CREATE INDEX IF NOT EXISTS pending ON attempts(nextCheckMs) WHERE quantity > 0 AND settlement IS NULL;
    `);
  }

  close() { this.db.close(); }

  private record(report: RawDecisionReport, entry: PaperAttempt) {
    // Serialize exposure checks with entry creation, including across terminal processes.
    this.db.exec('BEGIN IMMEDIATE');
    try {
      const today = Math.floor(this.clock() / 86400000) * 86400000;
      const open = this.db.prepare('SELECT count(*) AS n FROM attempts WHERE quantity > 0 AND settlement IS NULL').get()!;
      const day = this.db.prepare('SELECT coalesce(sum(net),0) AS pnl FROM attempts WHERE recordedMs >= ?').get(today)!;
      // Five positions of at most five contracts also bound total exposure below $25.
      if (Number(open.n) >= 5 || Number(day.pnl) <= -50) {
        this.message = 'Entries paused by paper exposure or daily loss limit';
      } else {
        const result = this.db.prepare(`INSERT INTO attempts(ticker,closeMs,report,entry,quantity,nextCheckMs)
          VALUES(?,?,?,?,?,?) ON CONFLICT DO NOTHING`).run(entry.ticker, entry.closeMs,
          JSON.stringify(report), JSON.stringify(entry), entry.quantity, entry.closeMs);
        this.message = result.changes ? (entry.quantity ? 'Paper fill recorded' : 'No fill recorded') : 'Window already tracked';
      }
      this.db.exec('COMMIT');
    } catch (error) {
      this.db.exec('ROLLBACK');
      throw error;
    }
  }

  private async observe() {
    const report = (await this.reports()).at(-1);
    if (!report) return 'Waiting for a current monitor report';
    if (this.db.prepare('SELECT 1 FROM attempts WHERE closeMs = ? OR ticker = ?')
        .get(Date.parse(report.close_time_utc), report.contract_ticker)) return 'Window already tracked';
    if (!eligible(report, this.clock())) return 'Monitoring · waiting for an eligible paper signal';
    const data = await publicJson(KALSHI + '/' + report.contract_ticker + '/orderbook?depth=10', this.request);
    const book = bookFrom(data, this.clock());
    const entry = book && attempt(report, book, this.clock());
    if (!entry) return 'Waiting for a fresh two-sided book and signal';
    this.record(report, entry);
    return this.message;
  }

  private async reconcile() {
    const now = this.clock();
    const due = this.db.prepare(`SELECT entry FROM attempts WHERE quantity > 0 AND settlement IS NULL
      AND closeMs <= ? AND nextCheckMs <= ? ORDER BY nextCheckMs LIMIT 1`).get(now, now);
    if (!due) return;
    const entry: PaperAttempt = JSON.parse(String(due.entry));
    if (!validTicker(entry.ticker)) throw new Error('Invalid paper ticker');
    const data = await publicJson(KALSHI + '/' + entry.ticker, this.request).catch(() => null);
    const recordedMs = this.clock();
    const final = settle(entry, data, recordedMs);
    if (final) {
      this.db.prepare(`UPDATE attempts SET settlement=?, recordedMs=?, net=?, nextCheckMs=0
        WHERE ticker=? AND settlement IS NULL`).run(JSON.stringify(final), recordedMs, final.net, entry.ticker);
    } else {
      const delay = recordedMs - entry.closeMs < 3600000 ? 60_000 : 3600000;
      this.db.prepare('UPDATE attempts SET nextCheckMs=? WHERE ticker=? AND settlement IS NULL')
        .run(recordedMs + delay, entry.ticker);
    }
  }

  async tick() {
    if (this.busy) return;
    this.busy = true;
    try {
      await this.reconcile();
      this.message = await this.observe();
    } catch {
      this.message = 'Paper check unavailable · retrying';
    } finally {
      this.checkedMs = this.clock();
      this.busy = false;
    }
  }

  snapshot(): PaperSnapshot {
    const now = this.clock();
    const rows = this.db.prepare(`SELECT report,entry,settlement,nextCheckMs,recordedMs
      FROM attempts ORDER BY closeMs DESC LIMIT 200`).all();
    const decisions: RawDecisionReport[] = [];
    const outcomes: WindowOutcomeRecord[] = [];
    const positions: PaperPosition[] = [];
    for (const row of rows) {
      const entry: PaperAttempt = JSON.parse(String(row.entry));
      if (entry.receivedMs > now) continue;
      const position: PaperPosition = { ...entry, nextCheckMs: Number(row.nextCheckMs),
        settlement: row.settlement && Number(row.recordedMs) <= now && entry.closeMs <= now
          ? JSON.parse(String(row.settlement)) : null };
      positions.push(position);
      decisions.push(JSON.parse(String(row.report)));
      if (entry.quantity) outcomes.push({
        contract_ticker: entry.ticker, close_time_utc: new Date(entry.closeMs).toISOString(),
        settlement_price: position.settlement?.settlementPrice ?? null,
        outcome: position.settlement?.result ?? 'UNRESOLVED',
        paper_closed_pnl: position.settlement?.net ?? null,
        exit_status: position.settlement ? 'closed' : 'unresolved',
      });
    }
    const performance = computeSessionPerformance({ decisions, outcomes, provenance: 'connected', clockMs: now });
    performance.exclusionsNote = 'Last 200 paper attempts. Only confirmed settlements contribute to net P&L. Unfilled attempts have no return.';
    return { message: this.message, checkedMs: this.checkedMs, positions, performance };
  }
}
