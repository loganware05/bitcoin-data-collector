import type { BidLevel, Candle, ContractBook, MarketSnapshot, RawDecisionReport, TradeRecord } from '../src/domain/types.ts';
import { deduplicateTrades } from '../src/domain/trades.ts';
import { readBoundedText } from './readOnlyProxy.ts';

const COINBASE = 'https://api.exchange.coinbase.com/products/BTC-USD';
export const KALSHI = 'https://external-api.kalshi.com/trade-api/v2/markets';

function decimal(value: unknown): number {
  if (typeof value === 'string' && /^\d+(\.\d+)?$/.test(value)) value = Number(value);
  return typeof value === 'number' && Number.isFinite(value) ? value : NaN;
}

export function candlesFrom(data: unknown, now: number): Candle[] | null {
  if (!Array.isArray(data)) return null;
  const bars = new Map<number, Candle>();
  for (const row of data) {
    if (!Array.isArray(row) || row.length !== 6) continue;
    const [sec, low, high, open, close, volume] = row.map(decimal);
    if (!Number.isSafeInteger(sec) || sec % 60 !== 0 || (sec + 60) * 1000 > now ||
        sec * 1000 < now - 100 * 60_000 || !(low > 0 && low <= Math.min(open, close) &&
        high >= Math.max(open, close) && volume >= 0)) continue;
    bars.set(sec, { time_sec: sec, time_utc: new Date(sec * 1000).toISOString(),
      open, high, low, close, volume, source: 'coinbase_1m' });
  }
  return bars.size ? [...bars.values()].sort((a, b) => a.time_sec - b.time_sec).slice(-90) : null;
}

export function printsFrom(data: unknown, now: number, market?: RawDecisionReport): TradeRecord[] | null {
  const rows = market && data && typeof data === 'object' && 'trades' in data ? data.trades : data;
  if (!Array.isArray(rows)) return null;
  const result: TradeRecord[] = [];
  for (const row of rows) {
    if (!row || typeof row !== 'object') continue;
    const time = market ? row.created_time : row.time;
    const ms = typeof time === 'string' ? Date.parse(time) : NaN;
    if (!Number.isFinite(ms) || ms > now || ms < now - 900_000) continue;
    if (market && (row.ticker !== market.contract_ticker || ms < Date.parse(market.open_time_utc) ||
        ms >= Date.parse(market.close_time_utc))) continue;
    // Coinbase reports the maker side. Both panels display the aggressor.
    const side = market ? row.taker_outcome_side ?? row.taker_side : row.side;
    if (market ? side !== 'yes' && side !== 'no' : side !== 'buy' && side !== 'sell') continue;
    const price = decimal(market ? (side === 'yes' ? row.yes_price_dollars : row.no_price_dollars) : row.price);
    const quantity = decimal(market ? row.count_fp : row.size);
    if (!(price > 0 && quantity > 0) || (market && price >= 1)) continue;
    if (typeof row.trade_id !== 'string' && !Number.isSafeInteger(row.trade_id)) continue;
    const id = String(row.trade_id);
    if (!/^[\w-]{1,100}$/.test(id)) continue;
    result.push({
      trade_id: id, timestamp: new Date(ms).toISOString(), time_sec: Math.floor(ms / 1000),
      contract_ticker: market?.contract_ticker ?? null,
      venue: market ? 'Kalshi' : 'Coinbase', venue_kind: market ? 'kalshi_contract' : 'btc_exchange',
      side: market ? (side === 'yes' ? 'YES' : 'NO') : (side === 'buy' ? 'SELL' : 'BUY'),
      price, quantity, source: market ? 'kalshi_api' : 'coinbase_spot',
    });
  }
  return rows.length && !result.length ? null : deduplicateTrades(result).slice(0, 100);
}

function ladder(rows: unknown): BidLevel[] | null {
  if (!Array.isArray(rows)) return null;
  const bids = new Map<number, number>();
  for (const row of rows) {
    if (!Array.isArray(row) || row.length !== 2) return null;
    const [price, size] = row.map(decimal);
    if (!(price > 0 && price < 1 && size > 0) || bids.has(price)) return null;
    bids.set(price, size);
  }
  return [...bids].sort(([a], [b]) => b - a).slice(0, 10).map(([price, size]) => ({ price, size }));
}

export function bookFrom(data: unknown, receivedAt: number): ContractBook | null {
  if (!data || typeof data !== 'object' || !('orderbook_fp' in data)) return null;
  const book = data.orderbook_fp;
  if (!book || typeof book !== 'object' || !('yes_dollars' in book) || !('no_dollars' in book)) return null;
  const yes = ladder(book.yes_dollars ?? []);
  const no = ladder(book.no_dollars ?? []);
  return yes && no ? { yes, no, receivedAt } : null;
}

// Cache only the current key per feed. Concurrent browser tabs share one request.
function cached<T>(clock: () => number, life: number) {
  let entry: { key: string; expires: number; result: Promise<T | null> } | undefined;
  return (key: string, load: () => Promise<T | null>) => {
    if (!entry || key !== entry.key || clock() >= entry.expires) {
      entry = { key, expires: clock() + life, result: load().catch(() => null) };
    }
    return entry.result;
  };
}

export async function publicJson(url: string, request = fetch): Promise<unknown> {
  const response = await request(url, { method: 'GET', redirect: 'error',
    signal: AbortSignal.timeout(4000), headers: { Accept: 'application/json' } });
  if (!response.ok) {
    await response.body?.cancel();
    throw new Error('Market data unavailable');
  }
  return JSON.parse(await readBoundedText(response, 512 * 1024));
}

export function createMarketReader(clock = Date.now, request = fetch) {
  const candles = cached<Candle[]>(clock, 20_000);
  const book = cached<ContractBook>(clock, 5_000);
  const spot = cached<TradeRecord[]>(clock, 5_000);
  const contracts = cached<TradeRecord[]>(clock, 5_000);

  const get = (url: string) => publicJson(url, request);

  return async (market: RawDecisionReport): Promise<MarketSnapshot | null> => {
    const ticker = market.contract_ticker;
    const close = Date.parse(market.close_time_utc);
    if (!/^KXBTC15M-[A-Z0-9.-]{1,48}$/.test(ticker) ||
        !(Date.parse(market.open_time_utc) <= clock() && clock() < close)) return null;
    const end = Math.floor(clock() / 60000) * 60;
    const [bars, btc, trades, depth] = await Promise.all([
      candles(String(end), async () => candlesFrom(await get(
        COINBASE + '/candles?granularity=60&start=' + (end - 5400) + '&end=' + end), clock())),
      spot('BTC-USD', async () => printsFrom(await get(COINBASE + '/trades?limit=100'), clock())),
      contracts(ticker, async () => printsFrom(await get(
        KALSHI + '/trades?ticker=' + ticker + '&limit=100'), clock(), market)),
      book(ticker, async () => bookFrom(await get(
        KALSHI + '/' + ticker + '/orderbook?depth=10'), clock())),
    ]);
    if (clock() >= close) return null;
    return { ticker, candles: bars, spot: btc, contracts: trades, book: depth, receivedAt: clock() };
  };
}
