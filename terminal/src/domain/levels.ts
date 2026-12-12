import { parseUtcMs } from './clock';
import type { Candle, DynamicLevel, EngineLevel } from './types';

/**
 * Computes dynamic support/resistance levels with ZERO look-ahead.
 * - Uses engine-supplied levels where available (only after their confirmed_at_utc <= clockMs).
 * - Otherwise uses an explicitly labeled chart-only heuristic: swing high/low confirmed strictly
 *   by 2 completed bars on either side (i - 2, i - 1, i, i + 1, i + 2).
 *   A swing at bar `i` is only confirmed once bar `i + 2` has completed, so confirmedTimeSec
 *   equals candles[i + 2].time_sec + 60 (the bar's close) and is NEVER drawn before confirmation.
 */
export function computeDynamicLevels(params: {
  candles: Candle[];
  clockMs: number;
  engineLevels?: EngineLevel[];
  maxHeuristicLevels?: number;
}): DynamicLevel[] {
  const { candles, clockMs, engineLevels, maxHeuristicLevels = 4 } = params;
  const clockSec = Math.floor(clockMs / 1000);

  if (engineLevels && engineLevels.length > 0) {
    const visibleEngine: DynamicLevel[] = [];
    for (const lvl of engineLevels) {
      const confirmedMs = parseUtcMs(lvl.confirmed_at_utc);
      if (confirmedMs === null || confirmedMs > clockMs) continue;
      const confirmedSec = Math.floor(confirmedMs / 1000);
      visibleEngine.push({
        id: lvl.id,
        price: lvl.price,
        kind:
          lvl.kind === 'resistance'
            ? 'engine_resistance'
            : lvl.kind === 'support'
              ? 'engine_support'
              : 'engine_reference',
        label: lvl.label,
        origin: 'engine',
        originDescription: 'Engine-supplied dynamic level (not chart-derived).',
        pivotTimeSec: confirmedSec,
        confirmedTimeSec: confirmedSec,
      });
    }
    return visibleEngine;
  }

  // Only consider completed bars whose close time (time_sec + 60) <= clockSec
  const completed = candles
    .filter((c) => c.time_sec + 60 <= clockSec)
    .sort((a, b) => a.time_sec - b.time_sec);

  if (completed.length < 5) return [];

  const detected: DynamicLevel[] = [];

  for (let i = 2; i <= completed.length - 3; i++) {
    const prev2 = completed[i - 2];
    const prev1 = completed[i - 1];
    const cur = completed[i];
    const next1 = completed[i + 1];
    const next2 = completed[i + 2];

    const confirmedTimeSec = next2.time_sec + 60;
    if (confirmedTimeSec > clockSec) continue;

    const isSwingHigh =
      cur.high > prev2.high &&
      cur.high > prev1.high &&
      cur.high >= next1.high &&
      cur.high > next2.high;

    const isSwingLow =
      cur.low < prev2.low &&
      cur.low < prev1.low &&
      cur.low <= next1.low &&
      cur.low < next2.low;

    if (isSwingHigh) {
      detected.push({
        id: `sh-${cur.time_sec}`,
        price: cur.high,
        kind: 'swing_high',
        label: 'Chart Swing High (2-bar)',
        origin: 'chart_heuristic',
        originDescription:
          'Chart-only heuristic: pivot high confirmed by 2 completed 1m bars on either side. Drawn from confirmation time onward; does not feed into recommendations.',
        pivotTimeSec: cur.time_sec,
        confirmedTimeSec,
      });
    }

    if (isSwingLow) {
      detected.push({
        id: `sl-${cur.time_sec}`,
        price: cur.low,
        kind: 'swing_low',
        label: 'Chart Swing Low (2-bar)',
        origin: 'chart_heuristic',
        originDescription:
          'Chart-only heuristic: pivot low confirmed by 2 completed 1m bars on either side. Drawn from confirmation time onward; does not feed into recommendations.',
        pivotTimeSec: cur.time_sec,
        confirmedTimeSec,
      });
    }
  }

  // Return the most recent confirmed swing highs and lows up to maxHeuristicLevels
  const recentHighs = detected.filter((d) => d.kind === 'swing_high').slice(-Math.ceil(maxHeuristicLevels / 2));
  const recentLows = detected.filter((d) => d.kind === 'swing_low').slice(-Math.floor(maxHeuristicLevels / 2));
  return [...recentHighs, ...recentLows].sort((a, b) => a.confirmedTimeSec - b.confirmedTimeSec);
}
