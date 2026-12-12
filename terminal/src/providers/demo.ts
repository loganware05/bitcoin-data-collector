import { parseUtcMs } from '../domain/clock';
import type {
  Candle,
  DemoScenarioId,
  RawDecisionReport,
  ReplayBundle,
  TradeRecord,
  WindowOutcomeRecord,
} from '../domain/types';

export const OPENING_CLOCK_ISO = '2026-12-09T14:08:18Z';
export const OPENING_CLOCK_MS = Date.parse(OPENING_CLOCK_ISO);

/**
 * Synthetic raw decision fixture matching the Python report shape exactly.
 * Wrapped in provenance="demo" outside the report; never awarded verified status.
 */
export const OPENING_FIXTURE_REPORT: RawDecisionReport = {
  series: 'KXBTC15M',
  contract_ticker: 'KXBTC15M-DEMO-001',
  event_ticker: 'DEMO-001',
  title: 'BTC 15-minute sample window',
  open_time_utc: '2026-12-09T14:00:00Z',
  close_time_utc: '2026-12-09T14:15:00Z',
  timestamp: '2026-12-09T14:08:18Z',
  time_remaining_seconds: 402,
  target_price: 94300,
  settlement_index: 94352.18,
  settlement_index_source: 'fixture',
  spot_price: 94354.6,
  spot_source: 'demo_spot_composite',
  model_probability_up: 0.61,
  model_probability_down: 0.39,
  yes_bid: 0.57,
  yes_ask: 0.59,
  no_bid: 0.41,
  no_ask: 0.43,
  bid_ask_spread: 0.02,
  fee_per_contract: 0.02,
  yes_net_edge: 0,
  no_net_edge: -0.06,
  net_edge: null,
  liquidity_score: null,
  forecast_confidence: null,
  recommendation: 'NO TRADE',
  reason: 'The expected YES advantage is consumed by the ask and modeled fee.',
  drivers: ['BTC above target', 'No positive edge after modeled costs'],
  approved_for_execution: false,
  counts_as_edge_evidence: false,
};

/**
 * Deterministic mulberry32 PRNG — guarantees identical synthetic data across renders and sessions.
 */
function mulberry32(seed: number): () => number {
  let t = seed >>> 0;
  return () => {
    t += 0x6d2b79f5;
    let r = Math.imul(t ^ (t >>> 15), 1 | t);
    r ^= r + Math.imul(r ^ (r >>> 7), 61 | r);
    return ((r ^ (r >>> 14)) >>> 0) / 4294967296;
  };
}

function round2(n: number): number {
  return Math.round(n * 100) / 100;
}

export interface DemoDataset {
  bundle: ReplayBundle;
  scenarioClocks: Record<DemoScenarioId, number>;
}

let cachedDemoDataset: DemoDataset | null = null;

/**
 * Builds the deterministic 3-window (+45m warm-up) synthetic dataset.
 * Window 1: 14:00–14:15 UTC (KXBTC15M-DEMO-001, target $94,300) — includes exact opening fixture at 14:08:18Z
 * Window 2: 14:15–14:30 UTC (KXBTC15M-DEMO-002, target $94,365) — illustrative BUY YES with research paper plan
 * Window 3: 14:30–14:45 UTC (KXBTC15M-DEMO-003, target $94,320) — illustrative BUY NO
 * Beyond 14:45:00 UTC — intentionally no report to demonstrate "Awaiting next market."
 */
export function getDemoDataset(): DemoDataset {
  if (cachedDemoDataset) return cachedDemoDataset;

  const rng = mulberry32(20261209);
  const startMs = Date.parse('2026-12-09T13:15:00Z'); // 45 min warm-up before 14:00
  const totalMinutes = 91; // 13:15 -> 14:45 inclusive

  // Target anchor closes at key minutes so the price path coherently supports all 3 windows
  // and produces crisp confirmed 2-bar swing highs/lows before and during each window.
  const anchors: Record<number, number> = {
    0: 94185,
    8: 94265, // early swing high
    15: 94160, // swing low
    24: 94295, // swing high
    32: 94210, // swing low
    40: 94318, // swing high near open
    45: 94300, // 14:00 window 1 open (target = 94300)
    48: 94272, // dip below target
    51: 94368, // swing high
    53: 94352.18, // 14:08 opening fixture close
    57: 94340,
    60: 94365, // 14:15 window 2 open (target = 94365)
    63: 94398,
    66: 94436.4, // 14:21 illustrative YES
    70: 94462, // swing high
    74: 94418,
    75: 94320, // 14:30 window 3 open (target = 94320)
    78: 94295,
    81: 94248.5, // 14:36 illustrative NO
    85: 94218, // swing low
    90: 94255, // 14:45 window 3 close
  };

  const anchorKeys = Object.keys(anchors)
    .map(Number)
    .sort((a, b) => a - b);

  function targetPriceAtMinute(m: number): number {
    if (anchors[m] !== undefined) return anchors[m];
    let left = anchorKeys[0];
    let right = anchorKeys[anchorKeys.length - 1];
    for (let i = 0; i < anchorKeys.length - 1; i++) {
      if (m >= anchorKeys[i] && m <= anchorKeys[i + 1]) {
        left = anchorKeys[i];
        right = anchorKeys[i + 1];
        break;
      }
    }
    const frac = right === left ? 0 : (m - left) / (right - left);
    return anchors[left] + (anchors[right] - anchors[left]) * frac;
  }

  const candles: Candle[] = [];
  let prevClose = 94185;

  for (let m = 0; m < totalMinutes; m++) {
    const tMs = startMs + m * 60_000;
    const tSec = Math.floor(tMs / 1000);
    const open = round2(prevClose);
    const isExactAnchor = anchors[m] !== undefined;
    const noise = isExactAnchor ? 0 : (rng() - 0.5) * 26;
    const close = round2(targetPriceAtMinute(m) + noise);
    const bodyHigh = Math.max(open, close);
    const bodyLow = Math.min(open, close);
    const upperWick = round2(4 + rng() * 14);
    const lowerWick = round2(4 + rng() * 14);
    const high = round2(bodyHigh + upperWick);
    const low = round2(bodyLow - lowerWick);
    const volume = round2(12 + rng() * 48 + (Math.abs(close - open) / 10) * 6);

    candles.push({
      time_utc: new Date(tMs).toISOString(),
      time_sec: tSec,
      open,
      high,
      low,
      close,
      volume,
      source: 'demo_ohlcv_synth',
    });

    prevClose = close;
  }

  // Build coherent decision reports across the 3 consecutive 15-minute windows
  const decisions: RawDecisionReport[] = [
    // --- Window 1: KXBTC15M-DEMO-001 (14:00 - 14:15 UTC, target $94,300) ---
    {
      ...OPENING_FIXTURE_REPORT,
      timestamp: '2026-12-09T14:02:10Z',
      time_remaining_seconds: 770,
      settlement_index: 94286.4,
      spot_price: 94288.9,
      model_probability_up: 0.46,
      model_probability_down: 0.54,
      yes_bid: 0.45,
      yes_ask: 0.47,
      no_bid: 0.53,
      no_ask: 0.55,
      bid_ask_spread: 0.02,
      fee_per_contract: 0.02,
      yes_net_edge: -0.03,
      no_net_edge: -0.03,
      recommendation: 'NO TRADE',
      reason: 'Price near strike early in window; neither side clears ask and modeled fee.',
      drivers: ['BTC $13.60 below target', 'Spread + fee exceeds raw model edge'],
    },
    {
      ...OPENING_FIXTURE_REPORT,
      timestamp: '2026-12-09T14:05:30Z',
      time_remaining_seconds: 570,
      settlement_index: 94331.5,
      spot_price: 94333.2,
      model_probability_up: 0.57,
      model_probability_down: 0.43,
      yes_bid: 0.54,
      yes_ask: 0.56,
      no_bid: 0.44,
      no_ask: 0.46,
      bid_ask_spread: 0.02,
      fee_per_contract: 0.02,
      yes_net_edge: -0.01,
      no_net_edge: -0.05,
      recommendation: 'NO TRADE',
      reason: 'Model leans UP (+2 pp vs midpoint) but net edge remains negative after ask and 2¢ fee.',
      drivers: ['BTC reclaimed $94,300 target', 'Modeled fee consumes small edge'],
    },
    // Exact canonical opening fixture at 14:08:18Z
    { ...OPENING_FIXTURE_REPORT },
    {
      ...OPENING_FIXTURE_REPORT,
      timestamp: '2026-12-09T14:11:45Z',
      time_remaining_seconds: 195,
      settlement_index: 94344.2,
      spot_price: 94345.9,
      model_probability_up: 0.64,
      model_probability_down: 0.36,
      yes_bid: 0.61,
      yes_ask: 0.63,
      no_bid: 0.37,
      no_ask: 0.39,
      bid_ask_spread: 0.02,
      fee_per_contract: 0.02,
      yes_net_edge: -0.01,
      no_net_edge: -0.05,
      recommendation: 'NO TRADE',
      reason: 'Late-window quote tightened toward model UP; net edge after 2¢ modeled fee is -1¢.',
      drivers: ['BTC holding above $94,300', 'Ask repriced faster than model'],
    },
    {
      ...OPENING_FIXTURE_REPORT,
      timestamp: '2026-12-09T14:14:48Z',
      time_remaining_seconds: 12,
      settlement_index: 94361.8,
      spot_price: 94363.5,
      model_probability_up: 0.89,
      model_probability_down: 0.11,
      yes_bid: 0.87,
      yes_ask: 0.9,
      no_bid: 0.1,
      no_ask: 0.13,
      bid_ask_spread: 0.03,
      fee_per_contract: 0.02,
      yes_net_edge: -0.03,
      no_net_edge: -0.04,
      recommendation: 'NO TRADE',
      reason: 'Final seconds of window; wide closing spread removes positive expected value.',
      drivers: ['Near expiry (12s remaining)', 'Closing spread 3¢ + modeled fee 2¢'],
    },

    // --- Window 2: KXBTC15M-DEMO-002 (14:15 - 14:30 UTC, target $94,365) ---
    {
      series: 'KXBTC15M',
      contract_ticker: 'KXBTC15M-DEMO-002',
      event_ticker: 'DEMO-002',
      title: 'BTC 15-minute sample window #2',
      open_time_utc: '2026-12-09T14:15:00Z',
      close_time_utc: '2026-12-09T14:30:00Z',
      timestamp: '2026-12-09T14:15:01Z',
      time_remaining_seconds: 899,
      target_price: 94365,
      settlement_index: 94369.4,
      settlement_index_source: 'fixture',
      spot_price: 94371.1,
      spot_source: 'demo_spot_composite',
      model_probability_up: 0.52,
      model_probability_down: 0.48,
      yes_bid: 0.5,
      yes_ask: 0.52,
      no_bid: 0.48,
      no_ask: 0.5,
      bid_ask_spread: 0.02,
      fee_per_contract: 0.02,
      yes_net_edge: -0.02,
      no_net_edge: -0.04,
      net_edge: null,
      liquidity_score: 0.78,
      forecast_confidence: 0.62,
      recommendation: 'NO TRADE',
      reason: 'Fresh window opened near strike; monitoring for divergence against ask.',
      drivers: ['New window atomic rollover', 'Price +$4.40 above $94,365 target'],
      approved_for_execution: false,
      counts_as_edge_evidence: false,
    },
    {
      series: 'KXBTC15M',
      contract_ticker: 'KXBTC15M-DEMO-002',
      event_ticker: 'DEMO-002',
      title: 'BTC 15-minute sample window #2',
      open_time_utc: '2026-12-09T14:15:00Z',
      close_time_utc: '2026-12-09T14:30:00Z',
      timestamp: '2026-12-09T14:21:15Z',
      time_remaining_seconds: 525,
      target_price: 94365,
      settlement_index: 94436.4,
      settlement_index_source: 'fixture',
      spot_price: 94439.8,
      spot_source: 'demo_spot_composite',
      model_probability_up: 0.68,
      model_probability_down: 0.32,
      yes_bid: 0.6,
      yes_ask: 0.62,
      no_bid: 0.38,
      no_ask: 0.4,
      bid_ask_spread: 0.02,
      fee_per_contract: 0.02,
      yes_net_edge: 0.04,
      no_net_edge: -0.1,
      net_edge: 0.04,
      liquidity_score: 0.81,
      forecast_confidence: 0.74,
      recommendation: 'BUY YES',
      reason:
        'Illustrative synthetic BUY YES: model UP (68%) clears 62¢ YES ask plus 2¢ modeled fee for +4¢ net edge.',
      drivers: [
        'Settlement reference +$71.40 above $94,365 target',
        'Model UP exceeds YES ask + modeled fee by +4¢/contract',
        'Synthetic demo scenario (not live evidence)',
      ],
      approved_for_execution: false,
      counts_as_edge_evidence: false,
      paper_plan: {
        entry_price: 0.62,
        cut_price: 0.48,
        take_profit_price: 0.78,
        liquidation_basis: 'early_exit',
        source_note: 'Explicitly supplied by synthetic research fixture (early liquidation basis, not settlement).',
      },
    },
    {
      series: 'KXBTC15M',
      contract_ticker: 'KXBTC15M-DEMO-002',
      event_ticker: 'DEMO-002',
      title: 'BTC 15-minute sample window #2',
      open_time_utc: '2026-12-09T14:15:00Z',
      close_time_utc: '2026-12-09T14:30:00Z',
      timestamp: '2026-12-09T14:26:40Z',
      time_remaining_seconds: 200,
      target_price: 94365,
      settlement_index: 94442.1,
      settlement_index_source: 'fixture',
      spot_price: 94444.5,
      spot_source: 'demo_spot_composite',
      model_probability_up: 0.79,
      model_probability_down: 0.21,
      yes_bid: 0.77,
      yes_ask: 0.79,
      no_bid: 0.21,
      no_ask: 0.23,
      bid_ask_spread: 0.02,
      fee_per_contract: 0.02,
      yes_net_edge: -0.02,
      no_net_edge: -0.04,
      net_edge: null,
      liquidity_score: 0.75,
      forecast_confidence: 0.71,
      recommendation: 'NO TRADE',
      reason: 'YES ask repriced to 79¢; remaining edge is consumed by modeled fee.',
      drivers: ['BTC +$77.10 above target', 'Book caught up to model fair value'],
      approved_for_execution: false,
      counts_as_edge_evidence: false,
    },

    // --- Window 3: KXBTC15M-DEMO-003 (14:30 - 14:45 UTC, target $94,320) ---
    {
      series: 'KXBTC15M',
      contract_ticker: 'KXBTC15M-DEMO-003',
      event_ticker: 'DEMO-003',
      title: 'BTC 15-minute sample window #3',
      open_time_utc: '2026-12-09T14:30:00Z',
      close_time_utc: '2026-12-09T14:45:00Z',
      timestamp: '2026-12-09T14:31:05Z',
      time_remaining_seconds: 835,
      target_price: 94320,
      settlement_index: 94309.2,
      settlement_index_source: 'fixture',
      spot_price: 94306.8,
      spot_source: 'demo_spot_composite',
      model_probability_up: 0.45,
      model_probability_down: 0.55,
      yes_bid: 0.44,
      yes_ask: 0.46,
      no_bid: 0.54,
      no_ask: 0.56,
      bid_ask_spread: 0.02,
      fee_per_contract: 0.02,
      yes_net_edge: -0.03,
      no_net_edge: -0.03,
      net_edge: null,
      liquidity_score: 0.72,
      forecast_confidence: 0.65,
      recommendation: 'NO TRADE',
      reason: 'Early drift below strike; NO ask already reflects downward pressure.',
      drivers: ['BTC -$10.80 below $94,320 target', 'No positive net edge'],
      approved_for_execution: false,
      counts_as_edge_evidence: false,
    },
    {
      series: 'KXBTC15M',
      contract_ticker: 'KXBTC15M-DEMO-003',
      event_ticker: 'DEMO-003',
      title: 'BTC 15-minute sample window #3',
      open_time_utc: '2026-12-09T14:30:00Z',
      close_time_utc: '2026-12-09T14:45:00Z',
      timestamp: '2026-12-09T14:36:40Z',
      time_remaining_seconds: 500,
      target_price: 94320,
      settlement_index: 94248.5,
      settlement_index_source: 'fixture',
      spot_price: 94245.1,
      spot_source: 'demo_spot_composite',
      model_probability_up: 0.29,
      model_probability_down: 0.71,
      yes_bid: 0.32,
      yes_ask: 0.34,
      no_bid: 0.64,
      no_ask: 0.66,
      bid_ask_spread: 0.02,
      fee_per_contract: 0.02,
      yes_net_edge: -0.07,
      no_net_edge: 0.03,
      net_edge: 0.03,
      liquidity_score: 0.79,
      forecast_confidence: 0.72,
      recommendation: 'BUY NO',
      reason:
        'Illustrative synthetic BUY NO: model DOWN (71%) clears 66¢ NO ask plus 2¢ modeled fee for +3¢ net edge.',
      drivers: [
        'Settlement reference -$71.50 below $94,320 target',
        'Model DOWN clears NO ask + modeled fee by +3¢/contract',
        'Synthetic demo scenario (not live evidence)',
      ],
      approved_for_execution: false,
      counts_as_edge_evidence: false,
    },
  ];

  // Sample trades: clearly separating Kalshi contract executions vs BTC exchange spot trades
  const trades: TradeRecord[] = [
    // Window 1 Kalshi contract prints
    {
      trade_id: 'K-D001-01',
      timestamp: '2026-12-09T14:01:42Z',
      time_sec: Math.floor(Date.parse('2026-12-09T14:01:42Z') / 1000),
      contract_ticker: 'KXBTC15M-DEMO-001',
      venue: 'Kalshi (Demo)',
      venue_kind: 'kalshi_contract',
      side: 'NO',
      price: 0.54,
      quantity: 45,
      source: 'demo_trade_tape',
    },
    {
      trade_id: 'K-D001-02',
      timestamp: '2026-12-09T14:04:15Z',
      time_sec: Math.floor(Date.parse('2026-12-09T14:04:15Z') / 1000),
      contract_ticker: 'KXBTC15M-DEMO-001',
      venue: 'Kalshi (Demo)',
      venue_kind: 'kalshi_contract',
      side: 'YES',
      price: 0.55,
      quantity: 120,
      source: 'demo_trade_tape',
    },
    {
      trade_id: 'K-D001-03',
      timestamp: '2026-12-09T14:06:28Z',
      time_sec: Math.floor(Date.parse('2026-12-09T14:06:28Z') / 1000),
      contract_ticker: 'KXBTC15M-DEMO-001',
      venue: 'Kalshi (Demo)',
      venue_kind: 'kalshi_contract',
      side: 'UNKNOWN',
      price: 0.58,
      quantity: 80,
      source: 'demo_trade_tape',
    },
    {
      trade_id: 'K-D001-04',
      timestamp: '2026-12-09T14:07:54Z',
      time_sec: Math.floor(Date.parse('2026-12-09T14:07:54Z') / 1000),
      contract_ticker: 'KXBTC15M-DEMO-001',
      venue: 'Kalshi (Demo)',
      venue_kind: 'kalshi_contract',
      side: 'YES',
      price: 0.59,
      quantity: 210,
      source: 'demo_trade_tape',
    },
    {
      trade_id: 'K-D001-05',
      timestamp: '2026-12-09T14:10:12Z',
      time_sec: Math.floor(Date.parse('2026-12-09T14:10:12Z') / 1000),
      contract_ticker: 'KXBTC15M-DEMO-001',
      venue: 'Kalshi (Demo)',
      venue_kind: 'kalshi_contract',
      side: 'NO',
      price: 0.4,
      quantity: 95,
      source: 'demo_trade_tape',
    },
    // Window 2 Kalshi contract prints
    {
      trade_id: 'K-D002-01',
      timestamp: '2026-12-09T14:17:19Z',
      time_sec: Math.floor(Date.parse('2026-12-09T14:17:19Z') / 1000),
      contract_ticker: 'KXBTC15M-DEMO-002',
      venue: 'Kalshi (Demo)',
      venue_kind: 'kalshi_contract',
      side: 'YES',
      price: 0.56,
      quantity: 140,
      source: 'demo_trade_tape',
    },
    {
      trade_id: 'K-D002-02',
      timestamp: '2026-12-09T14:20:48Z',
      time_sec: Math.floor(Date.parse('2026-12-09T14:20:48Z') / 1000),
      contract_ticker: 'KXBTC15M-DEMO-002',
      venue: 'Kalshi (Demo)',
      venue_kind: 'kalshi_contract',
      side: 'YES',
      price: 0.62,
      quantity: 320,
      source: 'demo_trade_tape',
    },
    {
      trade_id: 'K-D002-03',
      timestamp: '2026-12-09T14:24:05Z',
      time_sec: Math.floor(Date.parse('2026-12-09T14:24:05Z') / 1000),
      contract_ticker: 'KXBTC15M-DEMO-002',
      venue: 'Kalshi (Demo)',
      venue_kind: 'kalshi_contract',
      side: 'NO',
      price: 0.25,
      quantity: 110,
      source: 'demo_trade_tape',
    },
    // Window 3 Kalshi contract prints
    {
      trade_id: 'K-D003-01',
      timestamp: '2026-12-09T14:33:11Z',
      time_sec: Math.floor(Date.parse('2026-12-09T14:33:11Z') / 1000),
      contract_ticker: 'KXBTC15M-DEMO-003',
      venue: 'Kalshi (Demo)',
      venue_kind: 'kalshi_contract',
      side: 'NO',
      price: 0.61,
      quantity: 185,
      source: 'demo_trade_tape',
    },
    {
      trade_id: 'K-D003-02',
      timestamp: '2026-12-09T14:36:18Z',
      time_sec: Math.floor(Date.parse('2026-12-09T14:36:18Z') / 1000),
      contract_ticker: 'KXBTC15M-DEMO-003',
      venue: 'Kalshi (Demo)',
      venue_kind: 'kalshi_contract',
      side: 'NO',
      price: 0.66,
      quantity: 275,
      source: 'demo_trade_tape',
    },
    // Separate BTC Spot Exchange Prints (never mixed with Kalshi contracts)
    {
      trade_id: 'BTC-SPOT-01',
      timestamp: '2026-12-09T14:05:11Z',
      time_sec: Math.floor(Date.parse('2026-12-09T14:05:11Z') / 1000),
      contract_ticker: null,
      venue: 'Coinbase BTC-USD (Demo)',
      venue_kind: 'btc_exchange',
      side: 'BUY',
      price: 94334.5,
      quantity: 1.85,
      source: 'demo_spot_tape',
    },
    {
      trade_id: 'BTC-SPOT-02',
      timestamp: '2026-12-09T14:07:40Z',
      time_sec: Math.floor(Date.parse('2026-12-09T14:07:40Z') / 1000),
      contract_ticker: null,
      venue: 'Kraken BTC-USD (Demo)',
      venue_kind: 'btc_exchange',
      side: 'BUY',
      price: 94355.0,
      quantity: 2.4,
      source: 'demo_spot_tape',
    },
    {
      trade_id: 'BTC-SPOT-03',
      timestamp: '2026-12-09T14:20:55Z',
      time_sec: Math.floor(Date.parse('2026-12-09T14:20:55Z') / 1000),
      contract_ticker: null,
      venue: 'Coinbase BTC-USD (Demo)',
      venue_kind: 'btc_exchange',
      side: 'BUY',
      price: 94438.2,
      quantity: 3.1,
      source: 'demo_spot_tape',
    },
    {
      trade_id: 'BTC-SPOT-04',
      timestamp: '2026-12-09T14:36:09Z',
      time_sec: Math.floor(Date.parse('2026-12-09T14:36:09Z') / 1000),
      contract_ticker: null,
      venue: 'Bitstamp BTC-USD (Demo)',
      venue_kind: 'btc_exchange',
      side: 'SELL',
      price: 94246.0,
      quantity: 2.65,
      source: 'demo_spot_tape',
    },
  ];

  // Window outcomes — strictly hidden by replay/performance until close_time_utc <= clockMs
  const outcomes: WindowOutcomeRecord[] = [
    {
      contract_ticker: 'KXBTC15M-DEMO-001',
      close_time_utc: '2026-12-09T14:15:00Z',
      settlement_price: 94365.0,
      outcome: 'YES',
      paper_closed_pnl: null,
      exit_status: 'no_trade',
    },
    {
      contract_ticker: 'KXBTC15M-DEMO-002',
      close_time_utc: '2026-12-09T14:30:00Z',
      settlement_price: 94418.0,
      outcome: 'YES',
      paper_closed_pnl: 1.8, // Illustrative synthetic closed paper P&L (5 contracts * +$0.36 net)
      exit_status: 'closed',
    },
    {
      contract_ticker: 'KXBTC15M-DEMO-003',
      close_time_utc: '2026-12-09T14:45:00Z',
      settlement_price: 94255.0,
      outcome: 'NO',
      paper_closed_pnl: 1.6, // Illustrative synthetic closed paper P&L
      exit_status: 'closed',
    },
  ];

  const bundle: ReplayBundle = {
    schema_version: 'btc15.bundle.v1',
    provenance: 'demo',
    label: 'Deterministic Synthetic Demo (3 Windows + 45m Warm-Up)',
    decisions,
    candles,
    trades,
    outcomes,
    candlesMode: 'ohlcv',
  };

  const scenarioClocks: Record<DemoScenarioId, number> = {
    no_trade: OPENING_CLOCK_MS, // 14:08:18Z -> 06:42 remaining, +$52.18, 61% vs 58%, 0c edge, NO TRADE
    illustrative_yes: Date.parse('2026-12-09T14:21:15Z'), // Window 2 -> BUY YES (+4c)
    illustrative_no: Date.parse('2026-12-09T14:36:40Z'), // Window 3 -> BUY NO (+3c)
    stale_feed: Date.parse('2026-12-09T14:22:03Z'), // 48s after 14:21:15Z BUY YES -> suppressed due to stale feed
    missing_reference: OPENING_CLOCK_MS, // Overrides settlement_index -> null
    rollover: Date.parse('2026-12-09T14:14:52Z'), // 8s before 14:15:00Z atomic rollover into DEMO-002
  };

  cachedDemoDataset = { bundle, scenarioClocks };
  return cachedDemoDataset;
}

/**
 * Resolves the active raw decision report at a given demo clock & scenario,
 * applying atomic rollover (never carrying an expired contract into the next window)
 * and scenario-specific fault injection (stale_feed, missing_reference).
 */
export function resolveDemoActiveReport(params: {
  bundle: ReplayBundle;
  clockMs: number;
  scenario: DemoScenarioId;
}): {
  activeReport: RawDecisionReport | null;
  activeSpotPrice: number | null;
  activeSpotSource: string;
} {
  const { bundle, clockMs, scenario } = params;

  // Find reports whose [open_time_utc, close_time_utc) contains clockMs AND timestamp <= clockMs
  const eligibleReports = bundle.decisions.filter((r) => {
    const openMs = parseUtcMs(r.open_time_utc);
    const closeMs = parseUtcMs(r.close_time_utc);
    const tsMs = parseUtcMs(r.timestamp);
    if (openMs === null || closeMs === null || tsMs === null) return false;
    return clockMs >= openMs && clockMs < closeMs && tsMs <= clockMs;
  });

  let latest: RawDecisionReport | null =
    eligibleReports.length > 0 ? eligibleReports[eligibleReports.length - 1] : null;

  // Scenario-specific synthetic fault states
  if (latest && scenario === 'missing_reference') {
    latest = {
      ...latest,
      timestamp: new Date(clockMs).toISOString(),
      settlement_index: null,
      settlement_index_source: null,
      recommendation: 'BUY YES', // Raw directional recommendation that MUST be suppressed
      reason: 'Settlement index feed missing; directional call suppressed by client safety check.',
    };
  } else if (latest && scenario === 'stale_feed') {
    // Keep the 14:21:15Z BUY YES timestamp untouched while clock is at 14:22:03Z (48s old > 30s limit)
    // If user stays on stale_feed after advancing, force timestamp at least 48s behind clock
    const tsMs = parseUtcMs(latest.timestamp) ?? clockMs;
    if (clockMs - tsMs <= 30_000) {
      latest = {
        ...latest,
        timestamp: new Date(clockMs - 48_000).toISOString(),
      };
    }
  } else if (latest) {
    // Keep demo timestamp fresh within active window during live demo playback (except stale_feed)
    const tsMs = parseUtcMs(latest.timestamp) ?? clockMs;
    const isExactOpening =
      scenario === 'no_trade' &&
      clockMs === OPENING_CLOCK_MS &&
      latest.contract_ticker === 'KXBTC15M-DEMO-001';
    if (!isExactOpening && clockMs - tsMs > 12_000) {
      // Simulate fresh 10s monitor heartbeat inside the same window without altering contract math
      const heartbeatMs = clockMs - ((clockMs - tsMs) % 10_000);
      latest = {
        ...latest,
        timestamp: new Date(heartbeatMs).toISOString(),
      };
    }
  }

  // Derive spot price from latest visible candle or report (kept distinct from settlement index)
  const clockSec = Math.floor(clockMs / 1000);
  const visibleCandles = bundle.candles.filter((c) => c.time_sec <= clockSec);
  const lastCandle = visibleCandles[visibleCandles.length - 1];
  const activeSpotPrice =
    latest?.spot_price ?? (lastCandle ? round2(lastCandle.close + 2.15) : null);

  return {
    activeReport: latest,
    activeSpotPrice,
    activeSpotSource: latest?.spot_source ?? 'demo_spot_composite',
  };
}
