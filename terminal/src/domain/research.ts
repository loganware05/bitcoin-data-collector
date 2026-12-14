import type { RawDecisionReport } from './types';

type Row = Record<string, unknown>;
function object(value: unknown): Row {
  return value && typeof value === 'object' && !Array.isArray(value) ? (value as Row) : {};
}
const number = (v: unknown, low = -1e10, high = 1e10) =>
  typeof v === 'number' && Number.isFinite(v) && v >= low && v <= high ? v : null;
const time = (v: unknown) => (typeof v === 'string' && /(?:Z|[+-]\d\d:\d\d)$/.test(v) ? Date.parse(v) : NaN);
const reasons = new Set(
  (
    'disabled missing_or_stale_index receipt_skew one_sided_book locked_or_crossed missing_book_time ' +
    'missing_book stale_quote invalid_book contract_or_session_changed no_active_contract insufficient_history sparse_history ' +
    'zero_volatility before_final_minute missing_samples await_settlement incomplete_coverage partial_contract zero_volume ' +
    'interrupted_flow trade_gap spot_gap late_spot_trade unsupported_rules invalid_grid missing_or_invalid_quote_time ' +
    'missing_or_ambiguous_rules missing_or_ambiguous_kalshi_coverage missing_or_ambiguous_coinbase_coverage'
  ).split(' '),
);
const reason = (v: unknown) =>
  typeof v === 'string' && reasons.has(v) ? v.replaceAll('_', ' ') : 'Invalid observation';

function measurement(raw: unknown, at: number, min?: number, max?: number) {
  const f = object(raw);
  const value = f.valid === true && time(f.at) === at ? number(f.value, min, max) : null;
  return { value, why: value !== null ? '' : raw == null ? 'Not recorded' : reason(f.reason) };
}

export type Research = ReturnType<typeof parseResearch>;
export type Sample = Research['samples'][number];

// Project trusted fields only. No arbitrary labels, errors, identifiers or filesystem metadata.
export function parseResearch(input: unknown, cutoff = Infinity) {
  const root = object(input);
  if (
    root.schema !== 'btc15.research.v1' ||
    (root.source !== 'synthetic' && root.source !== 'journal') ||
    !Array.isArray(root.observations) ||
    root.observations.length > 2000
  )
    throw Error('Invalid research export');
  const seen = new Set<string>();
  let run: unknown;
  const samples = root.observations
    .flatMap((raw) => {
      const report = object(raw),
        c = object(report.current),
        x = object(report.context_v1);
      const at = time(c.at),
        start = time(c.open_time),
        close = time(c.close_time),
        ticker = c.ticker;
      if (!Number.isFinite(at) || at > cutoff) return [];
      const target =
        typeof c.target_usd === 'string' && /^\d+(\.\d+)?$/.test(c.target_usd)
          ? number(Number(c.target_usd), 1)
          : null;
      if (
        report.version !== 'btc15-indicators-v1' ||
        report.mode !== 'observation' ||
        typeof report.run_id !== 'string' ||
        !report.run_id ||
        typeof ticker !== 'string' ||
        !/^KXBTC15M-[A-Z0-9.-]{1,48}$/.test(ticker) ||
        start % 900000 !== 0 ||
        close - start !== 900000 ||
        !(start <= at && at < close) ||
        !target
      )
        return [];
      if (run && report.run_id !== run) throw Error('Mixed research runs');
      run = report.run_id;
      const key = ticker + ':' + at;
      if (seen.has(key)) throw Error('Ambiguous research observation');
      seen.add(key);
      const indexTime = time(c.index_source),
        bookTime = time(c.book_source);
      const indexReceipt = time(c.index_received),
        bookReceipt = time(c.book_received);
      const indexOK =
        !c.index_error &&
        start <= indexTime &&
        indexTime <= indexReceipt &&
        indexReceipt <= at &&
        at - indexTime <= 30000;
      const index = indexOK ? number(c.index_usd, 1) : null;
      const probability = index !== null ? number(c.probability, 0, 1) : null;
      const aligned =
        !c.error &&
        start <= bookTime &&
        bookTime <= bookReceipt &&
        bookReceipt <= at &&
        at - bookTime <= 30000 &&
        Math.abs(bookReceipt - indexReceipt) <= 5000 &&
        number(c.spread, 0, 1) !== null &&
        Number(c.spread) > 0;
      const midpoint = aligned ? number(c.midpoint, 0, 1) : null;
      const status = c.error
        ? reason(c.error)
        : index === null || probability === null || midpoint === null
          ? 'Invalid observation'
          : 'Current';
      const gap =
        status === 'Current' ? measurement(report.gap60, at, -200, 200) : { value: null, why: status };
      const closing = time(object(x.closing).at) === at ? object(x.closing) : {};
      const unavailable = { value: null, why: 'Index unavailable' };
      const spread = measurement(x.liquidity, at, 0, 1);
      return [
        {
          at,
          start,
          close,
          ticker,
          target,
          index,
          probability,
          midpoint,
          status,
          gap,
          indexTime: index === null ? null : indexTime,
          bookTime: aligned ? bookTime : null,
          marketMove: gap.value === null ? null : number(object(report.gap60).market_change_pp, -100, 100),
          modelMove: gap.value === null ? null : number(object(report.gap60).model_change_pp, -100, 100),
          distance: index === null ? unavailable : measurement(report.distance_default, at),
          realized: index === null ? unavailable : measurement(report.distance_realized, at),
          closing: measurement(x.closing, at),
          observed: number(closing.observed, 0),
          scheduled: number(closing.scheduled, 1),
          flow: measurement(x.flow, at, -1, 1),
          spread,
          vwap: measurement(x.vwap, at, 1),
          yesAsk: spread.value === null ? null : number(object(object(x.liquidity).yes).five_ask, 0, 1),
          noAsk: spread.value === null ? null : number(object(object(x.liquidity).no).five_ask, 0, 1),
        },
      ];
    })
    .sort((a, b) => a.at - b.at);
  const comparisons = (Array.isArray(root.comparisons) ? root.comparisons.slice(0, 100) : []).flatMap(
    (raw) => {
      const r = object(raw),
        at = time(r.available_at);
      if (
        typeof r.basis !== 'string' ||
        typeof r.minutes !== 'string' ||
        !Number.isFinite(at) ||
        at > cutoff ||
        typeof r.model !== 'string' ||
        !/^[ABCD]-v\d{1,4}$/.test(r.model) ||
        !['settlement', 'early exit', 'pending'].includes(String(r.basis)) ||
        !['0–1', '1–5', '5–10', '10–15'].includes(String(r.minutes))
      )
        return [];
      const pending = r.basis === 'pending';
      const contracts = number(r.contracts, 0);
      if (contracts === null || !Number.isInteger(contracts)) return [];
      return [
        {
          at,
          model: r.model,
          band: String(r.minutes),
          basis: String(r.basis),
          contracts,
          missing: number(r.missing, 0, 1),
          brier: pending ? null : number(r.brier, 0, 1),
          calibration: pending ? null : number(r.calibration, 0, 1),
          net: pending ? null : number(r.net),
          drawdown: pending ? null : number(r.drawdown),
          low: pending ? null : number(r.low, -1, 1),
          high: pending ? null : number(r.high, -1, 1),
        },
      ];
    },
  );
  return { synthetic: root.source === 'synthetic', samples, comparisons };
}

export function visibleResearch(data: Research, active: RawDecisionReport | null, clock: number) {
  const samples = data.samples.filter(
    (p) =>
      active &&
      p.ticker === active.contract_ticker &&
      p.start === Date.parse(active.open_time_utc) &&
      p.close === Date.parse(active.close_time_utc) &&
      p.target === active.target_price &&
      p.at <= clock &&
      clock < p.close,
  );
  return { samples, comparisons: data.comparisons.filter((c) => c.at <= clock), synthetic: data.synthetic };
}

export function demoResearch(rows: RawDecisionReport[]): Research {
  return parseResearch({
    schema: 'btc15.research.v1',
    source: 'synthetic',
    observations: rows.map((r) => {
      const bid = r.yes_bid,
        ask = r.yes_ask;
      return {
        version: 'btc15-indicators-v1',
        mode: 'observation',
        run_id: 'demo',
        current: {
          at: r.timestamp,
          ticker: r.contract_ticker,
          open_time: r.open_time_utc,
          close_time: r.close_time_utc,
          target_usd: String(r.target_price),
          index_usd: r.settlement_index,
          probability: r.model_probability_up,
          midpoint: bid !== null && ask !== null ? (bid + ask) / 2 : null,
          spread: bid !== null && ask !== null ? ask - bid : null,
          book_source: r.timestamp,
          book_received: r.timestamp,
          index_source: r.timestamp,
          index_received: r.timestamp,
        },
      };
    }),
  });
}
