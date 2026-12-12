import { visibleBooks } from '../domain/depth';
import { parseUtcMs } from '../domain/clock';
import { computeDynamicLevels } from '../domain/levels';
import type {
  Candle,
  DynamicLevel,
  RawDecisionReport,
  ReplayBundle,
  TradeRecord,
  WindowOutcomeRecord,
} from '../domain/types';

export interface ReplayWindowOption {
  contract_ticker: string;
  open_time_utc: string;
  close_time_utc: string;
  openMs: number;
  closeMs: number;
  firstDecisionMs: number;
  decisionCount: number;
}

export interface ReplaySlice {
  clockMs: number;
  visibleCandles: Candle[];
  sampledDecisionPoints: Array<{ time_sec: number; value: number; timestamp: string }>;
  visibleDecisions: RawDecisionReport[];
  activeReport: RawDecisionReport | null;
  visibleTrades: TradeRecord[];
  books: ReturnType<typeof visibleBooks>;
  visibleLevels: DynamicLevel[];
  visibleOutcomes: WindowOutcomeRecord[];
  minClockMs: number;
  maxClockMs: number;
}

export function extractReplayWindows(bundle: ReplayBundle): ReplayWindowOption[] {
  const byTicker = new Map<string, RawDecisionReport[]>();
  for (const d of bundle.decisions) {
    const list = byTicker.get(d.contract_ticker) ?? [];
    list.push(d);
    byTicker.set(d.contract_ticker, list);
  }

  const windows: ReplayWindowOption[] = [];
  for (const [ticker, list] of byTicker.entries()) {
    const sorted = [...list].sort((a, b) => Date.parse(a.timestamp) - Date.parse(b.timestamp));
    const first = sorted[0];
    const openMs = parseUtcMs(first.open_time_utc) ?? Date.parse(first.timestamp);
    const closeMs = parseUtcMs(first.close_time_utc) ?? openMs + 15 * 60 * 1000;
    windows.push({
      contract_ticker: ticker,
      open_time_utc: first.open_time_utc,
      close_time_utc: first.close_time_utc,
      openMs,
      closeMs,
      firstDecisionMs: Date.parse(first.timestamp),
      decisionCount: sorted.length,
    });
  }

  return windows.sort((a, b) => a.openMs - b.openMs);
}

export function getBundleTimeBounds(bundle: ReplayBundle): { minClockMs: number; maxClockMs: number } {
  const times: number[] = [];
  for (const d of bundle.decisions) {
    const ts = parseUtcMs(d.timestamp);
    const close = parseUtcMs(d.close_time_utc);
    if (ts !== null) times.push(ts);
    if (close !== null) times.push(close);
  }
  for (const c of bundle.candles) {
    times.push(c.time_sec * 1000);
  }
  if (times.length === 0) {
    const now = Date.now();
    return { minClockMs: now, maxClockMs: now };
  }
  // Start replay timeline at the first decision open time (so warm-up candles remain visible as history)
  const firstOpenMs = bundle.decisions
    .map((d) => parseUtcMs(d.open_time_utc))
    .filter((v): v is number => v !== null)
    .sort((a, b) => a - b)[0];

  const minClockMs = firstOpenMs ?? Math.min(...times);
  const maxClockMs = Math.max(...times);
  return { minClockMs, maxClockMs };
}

/**
 * Strictly slices a ReplayBundle at clockMs with ZERO look-ahead:
 * - Only completed candles, including the full closing minute
 * - Only decisions with timestamp <= clockMs
 * - Active report must belong to the active window [open, close) containing clockMs (atomic rollover)
 * - Only trades with time_sec <= floor(clockMs / 1000)
 * - Only dynamic levels confirmed at or before clockMs
 * - Only outcomes whose close_time_utc <= clockMs
 */
export function sliceBundleAtClock(bundle: ReplayBundle, clockMs: number): ReplaySlice {
  const clockSec = Math.floor(clockMs / 1000);
  const { minClockMs, maxClockMs } = getBundleTimeBounds(bundle);

  const visibleCandles = bundle.candles
    .filter((c) => c.time_sec + 60 <= clockSec)
    .sort((a, b) => a.time_sec - b.time_sec);

  const visibleDecisions = bundle.decisions
    .filter((d) => {
      const ts = parseUtcMs(d.timestamp);
      return ts !== null && ts <= clockMs;
    })
    .sort((a, b) => Date.parse(a.timestamp) - Date.parse(b.timestamp));

  // Active report must match current 15-minute window [open_time_utc, close_time_utc)
  const activeWindowDecisions = visibleDecisions.filter((d) => {
    const openMs = parseUtcMs(d.open_time_utc);
    const closeMs = parseUtcMs(d.close_time_utc);
    if (openMs === null || closeMs === null) return false;
    return clockMs >= openMs && clockMs < closeMs;
  });

  const activeReport =
    activeWindowDecisions.length > 0
      ? activeWindowDecisions[activeWindowDecisions.length - 1]
      : null;

  const visibleTrades = bundle.trades
    .filter((t) => Date.parse(t.timestamp) <= clockMs)
    .sort((a, b) => Date.parse(b.timestamp) - Date.parse(a.timestamp));

  const visibleLevels = computeDynamicLevels({
    candles: visibleCandles,
    clockMs,
    engineLevels: activeReport?.engine_levels,
  });

  const visibleOutcomes = bundle.outcomes.filter((o) => {
    const closeMs = parseUtcMs(o.close_time_utc);
    return closeMs !== null && closeMs <= clockMs;
  });

  // For decision-only imports (no OHLCV candles), expose sampled reference points honestly
  const sampledDecisionPoints = visibleDecisions
    .filter((d) => typeof d.settlement_index === 'number' && Number.isFinite(d.settlement_index))
    .map((d) => ({
      time_sec: Math.floor(Date.parse(d.timestamp) / 1000),
      value: d.settlement_index as number,
      timestamp: d.timestamp,
    }));

  return {
    clockMs,
    visibleCandles,
    sampledDecisionPoints,
    visibleDecisions,
    activeReport,
    visibleTrades,
    books: visibleBooks(bundle.books, activeReport, clockMs),
    visibleLevels,
    visibleOutcomes,
    minClockMs,
    maxClockMs,
  };
}
