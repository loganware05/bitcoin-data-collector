// Populate a new, disposable browser-test ledger using the same worker as the collector.
import { existsSync } from 'node:fs';
import { OPENING_FIXTURE_REPORT } from '../src/providers/demo.ts';
import { PaperTracker } from '../server/paperTracker.ts';

const [directory, frozen] = process.argv.slice(2);
if (!directory || existsSync(directory) || !Number.isSafeInteger(Number(frozen))) throw new Error('Expected fresh test directory and clock');
const iso = (ms: number) => new Date(ms).toISOString();
const start = Math.floor(Number(frozen) / 900000) * 900000;
let clock = start;
let index = 0;
const tracker = new PaperTracker(directory, async () => [{
  ...OPENING_FIXTURE_REPORT, contract_ticker: 'KXBTC15M-TEST-' + index,
  timestamp: iso(clock), open_time_utc: iso(clock - 60000), close_time_utc: iso(clock + 840000),
  settlement_index_source: 'cf_benchmarks', counts_as_edge_evidence: true, recommendation: 'BUY YES',
  model_probability_up: .83, model_probability_down: .17, forecast_confidence: .8,
  net_edge: .22, yes_net_edge: .22, liquidity_score: .8,
}], () => clock, async input => {
  const url = new URL(String(input));
  if (url.pathname.endsWith('/orderbook')) return Response.json({ orderbook_fp: {
    yes_dollars: [['0.57', '20']], no_dollars: [[index === 2 ? '0.40' : '0.41', index === 4 ? '2.50' : '20']],
  } });
  const ticker = url.pathname.split('/').at(-1)!;
  const i = Number(ticker.split('-').at(-1));
  if (i === 3) return Response.json({ market: { status: 'closed' } });
  const close = start + (i - 3) * 900000;
  return Response.json({ market: { status: 'finalized', ticker, close_time: iso(close), settlement_ts: iso(close + 5000),
    result: i ? 'no' : 'yes', settlement_value_dollars: i ? '0.0000' : '1.0000', floor_strike: 94300,
    expiration_value: i ? '94295.00' : '94325.00' } });
});
for (; index < 5; index++) {
  clock = start + (index - 4) * 900000 + 60000;
  await tracker.tick();
}
tracker.close();
