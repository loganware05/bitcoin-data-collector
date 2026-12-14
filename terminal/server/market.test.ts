import assert from 'node:assert/strict';
import test from 'node:test';
import { bookFrom, candlesFrom, createMarketReader, printsFrom } from './market.ts';
import { bookState } from '../src/components/MarketPanels.tsx';
import { OPENING_FIXTURE_REPORT as report } from '../src/providers/demo.ts';
import { parseImportedContent } from '../src/domain/evidence.ts';
import { sliceBundleAtClock } from '../src/providers/replay.ts';

const now = Date.parse(report.timestamp);
const minute = Math.floor(now / 60_000) * 60;
const candle = [minute - 60, 87, 95, 90, 93, 1.2345];
const spot = { trade_id: 42, side: 'buy', size: '0.00001234', price: '92.85', time: report.timestamp };
const print = { trade_id: 'p', ticker: report.contract_ticker, created_time: report.timestamp,
  taker_outcome_side: 'no', yes_price_dollars: '0.2340', no_price_dollars: '0.7660', count_fp: '25.25' };
const book = { orderbook_fp: { yes_dollars: [['0.23', '100'], ['0.235', '15.15']], no_dollars: [['0.76', '20']] } };

test('normalizes Coinbase OHLCV and excludes incomplete, invalid and duplicate bars', () => {
  const bars = candlesFrom([candle, candle, [minute, ...candle.slice(1)], [minute - 120, 1, 2, 4, 1, 6],
    [minute - 180, 1, 2, 1, 2, null], [minute - 210, 1, 2, 1, 2, 1]], now);
  assert.deepEqual(bars, [{ time_sec: minute - 60, time_utc: new Date((minute - 60) * 1000).toISOString(),
    open: 90, high: 95, low: 87, close: 93, volume: 1.2345, source: 'coinbase_1m' }]);
});

test('uses the Kalshi taker price and Coinbase aggressor, retaining sub-cent and fractional sizes', () => {
  const trades = printsFrom({ trades: [print, print, { ...print, trade_id: 'b', ticker: 'wrong' },
    { ...print, trade_id: 'c', created_time: new Date(now + 1).toISOString() }] }, now, report);
  assert.equal(trades?.length, 1);
  assert.equal(trades[0].price, 0.766);
  assert.equal(trades[0].side, 'NO');
  assert.equal(trades[0].quantity, 25.25);
  assert.equal(printsFrom([spot], now)?.[0].side, 'SELL');
  assert.equal(printsFrom([spot], now)?.[0].quantity, 0.00001234);
  assert.deepEqual(printsFrom([], now), []);
  assert.equal(printsFrom([{ ...spot, size: '' }], now), null);
});

test('distinguishes missing, stale, empty, one-sided and crossed books', () => {
  const parsed = bookFrom(book, now);
  assert.deepEqual(parsed?.yes[0], { price: 0.235, size: 15.15 });
  assert.equal(bookState(parsed, now), 'Two-sided');
  assert.equal(bookState(parsed, now + 15001), 'Stale');
  assert.equal(bookState(null, now), 'Unavailable');
  assert.equal(bookState({ yes: [], no: [], receivedAt: now }, now), 'Empty');
  assert.equal(bookState({ ...parsed!, no: [] }, now), 'One-sided');
  assert.equal(bookState({ ...parsed!, no: [{ price: 0.8, size: 2 }] }, now), 'Locked or crossed');
  assert.equal(bookFrom({ orderbook_fp: { yes_dollars: [[52, 5]], no_dollars: [] } }, now), null);
});

test('shares requests, isolates provider failures and rejects arbitrary tickers and expired windows', async () => {
  let calls = 0;
  let clock = now;
  const read = createMarketReader(() => clock, async (input, init) => {
    calls++;
    const url = new URL(String(input));
    assert.equal(init?.method, 'GET');
    assert.equal(init?.redirect, 'error');
    if (url.pathname.endsWith('/orderbook')) return Response.json(book);
    if (url.pathname.endsWith('/candles')) return new Response('x'.repeat(524289));
    if (url.hostname === 'api.exchange.coinbase.com') return Response.json([spot]);
    return new Response('redacted', { status: 429 });
  });
  assert.equal(await read({ ...report, contract_ticker: 'KXBTC15M-X?url=bad' }), null);
  const [one, two] = await Promise.all([read(report), read(report)]);
  assert.equal(calls, 4);
  assert.deepEqual(one, two);
  assert.equal(one?.contracts, null);
  assert.equal(one?.candles, null);
  assert.equal(one?.book?.no[0].price, 0.76);
  assert.equal(one?.spot?.[0].side, 'SELL');
  clock += 6000;
  await read(report);
  assert.equal(calls, 7);
  clock = Date.parse(report.close_time_utc);
  assert.equal(await read(report), null);
});

test('Replay hides a full candle until its close and respects millisecond trade timestamps', () => {
  const start = minute * 1000;
  const bundle = parseImportedContent({ fileName: 'test.json', content: JSON.stringify({
    decisions: [report], candles: candlesFrom([candle], now), trades: printsFrom([spot], now),
  }) }).bundle!;
  assert.equal(sliceBundleAtClock(bundle, start - 1).visibleCandles.length, 0);
  assert.equal(sliceBundleAtClock(bundle, start).visibleCandles.length, 1);
  assert.equal(sliceBundleAtClock(bundle, now - 1).visibleTrades.length, 0);
  assert.equal(sliceBundleAtClock(bundle, now).visibleTrades.length, 1);
});

test('shared KXBTC15M fixed-point ladders retain best prices and fractional size', async () => {
  const { readFileSync } = await import('node:fs');
  const samples = JSON.parse(readFileSync(new URL(
    '../../tests/fixtures/kxbtc15m/quote_integrity.json', import.meta.url), 'utf8'));
  for (const sample of samples) {
    const parsed = bookFrom({ orderbook_fp: sample }, now);
    if (sample.blocked) {
      assert.ok(!parsed || bookState(parsed, now) !== 'Two-sided');
    } else {
      assert.ok(parsed);
      assert.equal(Number((1 - parsed.yes[0].price).toFixed(4)), sample.no);
      assert.equal(Number((1 - parsed.no[0].price).toFixed(4)), sample.yes);
      assert.equal(parsed.yes[0].size, Number(sample.yes_dollars[0][1]));
    }
  }
});
