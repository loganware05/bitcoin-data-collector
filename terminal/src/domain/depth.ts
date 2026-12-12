import type { BidLevel, RawDecisionReport, TimedBook } from './types';

function levels(value: unknown): BidLevel[] | null {
  if (!Array.isArray(value) || value.length > 10) return null;
  const result: BidLevel[] = [];
  let previous = 1;
  for (const row of value) {
    if (!Number.isFinite(row?.price) || row.price <= 0 || row.price >= previous ||
        !Number.isFinite(row.size) || row.size <= 0 || row.size > Number.MAX_SAFE_INTEGER) return null;
    result.push({ price: row.price, size: row.size });
    previous = row.price;
  }
  return result;
}

export function parseBooks(rows: unknown[], decisions: RawDecisionReport[]) {
  const windows = new Map(decisions.map(d => [d.contract_ticker, d]));
  const byTime = new Map<string, TimedBook | null>();
  for (const raw of rows) {
    if (!raw || typeof raw !== 'object') continue;
    const { ticker, yes, no, receivedAt } = raw as TimedBook;
    const report = windows.get(ticker);
    if (!report || !Number.isSafeInteger(receivedAt) || receivedAt < Date.parse(report.open_time_utc) ||
        receivedAt >= Date.parse(report.close_time_utc)) continue;
    const y = levels(yes), n = levels(no);
    if (!y || !n) continue;
    const key = ticker + '/' + receivedAt;
    const book = { ticker, yes: y, no: n, receivedAt };
    if (!byTime.has(key)) byTime.set(key, book);
    else if (JSON.stringify(book) !== JSON.stringify(byTime.get(key))) byTime.set(key, null);
  }
  return [...byTime.values()].filter((b): b is TimedBook => b !== null).sort((a, b) => a.receivedAt - b.receivedAt);
}

export function visibleBooks(books: TimedBook[] | undefined, report: RawDecisionReport | null, clock: number) {
  if (!report || clock >= Date.parse(report.close_time_utc) || Date.parse(report.timestamp) > clock) return [];
  return (books ?? []).filter(b => b.ticker === report.contract_ticker &&
    b.receivedAt >= Date.parse(report.open_time_utc) && b.receivedAt <= clock);
}

// Each column represents a single observation. Summing successive books would double-count resting bids.
export function liquidityGrid(books: TimedBook[], start: number, side: 'yes' | 'no') {
  const columns: (TimedBook | null)[] = Array(60).fill(null);
  for (const book of books) {
    const index = Math.floor((book.receivedAt - start) / 15_000);
    if (index >= 0 && index < columns.length && book.receivedAt > (columns[index]?.receivedAt ?? 0)) {
      columns[index] = book;
    }
  }
  return columns.map(book => {
    if (!book) return null;
    const sizes: number[] = Array(20).fill(0);
    for (const bid of book[side]) sizes[Math.floor(bid.price * 20)] += bid.size;
    return { sizes, time: book.receivedAt };
  });
}
