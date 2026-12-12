import type { FeedHealthEntry, FeedStatus, TerminalSettings } from './types';

export const FIFTEEN_MINUTES_MS = 15 * 60 * 1000;
export const FIFTEEN_MINUTES_SEC = 15 * 60;

export const DEFAULT_SETTINGS: TerminalSettings = {
  decisionTimeoutSeconds: 30,
  candleTimeoutSeconds: 120,
  tradeInactivitySeconds: 300,
  pollIntervalSeconds: 10,
  minTradeContracts: 25,
  minTradePremiumUsd: 20,
};

export function parseUtcMs(iso: string | null | undefined): number | null {
  if (!iso || typeof iso !== 'string') return null;
  const ms = Date.parse(iso);
  return Number.isFinite(ms) ? ms : null;
}

/**
 * Computes countdown strictly from close_time_utc and the selected clock, clamped at zero.
 */
export function computeTimeRemainingSeconds(
  closeTimeUtc: string | null | undefined,
  clockMs: number
): number {
  const closeMs = parseUtcMs(closeTimeUtc);
  if (closeMs === null || !Number.isFinite(clockMs)) return 0;
  const diffSec = Math.floor((closeMs - clockMs) / 1000);
  return Math.max(0, diffSec);
}

/**
 * Computes source age in seconds from source timestamp and active clock.
 * Negative skew (slightly ahead clock) is clamped to 0 for display unless severely future-dated.
 */
export function computeSourceAgeSeconds(
  sourceTimestampUtc: string | null | undefined,
  clockMs: number
): number | null {
  const srcMs = parseUtcMs(sourceTimestampUtc);
  if (srcMs === null || !Number.isFinite(clockMs)) return null;
  return Math.max(0, Math.round((clockMs - srcMs) / 1000));
}

/**
 * Computes the UTC 15-minute window start/end containing a given timestamp.
 */
export function getWindowBoundsMs(timestampMs: number): { openMs: number; closeMs: number } {
  const openMs = Math.floor(timestampMs / FIFTEEN_MINUTES_MS) * FIFTEEN_MINUTES_MS;
  return { openMs, closeMs: openMs + FIFTEEN_MINUTES_MS };
}

export function evaluateFeedHealth(params: {
  clockMs: number;
  settings: TerminalSettings;
  decisionTimestampUtc: string | null;
  decisionReceivedUtc: string | null;
  decisionSource: string;
  decisionDisconnected?: boolean;
  candleTimestampUtc: string | null;
  candleReceivedUtc: string | null;
  candleSource: string;
  candleMissing?: boolean;
  tradeTimestampUtc: string | null;
  tradeReceivedUtc: string | null;
  tradeSource: string;
  tradeFeedError?: boolean;
  connectionOnline: boolean;
}): FeedHealthEntry[] {
  const {
    clockMs,
    settings,
    decisionTimestampUtc,
    decisionReceivedUtc,
    decisionSource,
    decisionDisconnected,
    candleTimestampUtc,
    candleReceivedUtc,
    candleSource,
    candleMissing,
    tradeTimestampUtc,
    tradeReceivedUtc,
    tradeSource,
    tradeFeedError,
    connectionOnline,
  } = params;

  const decisionAge = computeSourceAgeSeconds(decisionTimestampUtc, clockMs);
  let decisionStatus: FeedStatus = 'healthy';
  let decisionDetail = `Within ${settings.decisionTimeoutSeconds}s freshness policy (10–15s monitor cadence).`;

  if (!connectionOnline || decisionDisconnected) {
    decisionStatus = 'disconnected';
    decisionDetail = 'Feed disconnected. Last known report retained and directional calls suppressed.';
  } else if (decisionAge === null) {
    decisionStatus = 'unavailable';
    decisionDetail = 'No timestamped decision report available for the active window.';
  } else if (decisionAge > settings.decisionTimeoutSeconds) {
    decisionStatus = 'stale';
    decisionDetail = `Source age ${decisionAge}s exceeds ${settings.decisionTimeoutSeconds}s timeout. Directional display suppressed.`;
  }

  const candleAge = computeSourceAgeSeconds(candleTimestampUtc, clockMs);
  let candleStatus: FeedStatus = 'healthy';
  let candleDetail = `1m candle feed within ${settings.candleTimeoutSeconds}s policy.`;
  if (!connectionOnline) {
    candleStatus = 'disconnected';
    candleDetail = 'Candle feed offline. Displaying last known historical bars.';
  } else if (candleMissing || candleAge === null) {
    candleStatus = 'unavailable';
    candleDetail = 'No OHLCV candle stream present (sampled reference points used if decisions exist).';
  } else if (candleAge > settings.candleTimeoutSeconds) {
    candleStatus = 'stale';
    candleDetail = `Latest candle timestamp is ${candleAge}s old (limit ${settings.candleTimeoutSeconds}s).`;
  }

  const tradeAge = computeSourceAgeSeconds(tradeTimestampUtc, clockMs);
  let tradeStatus: FeedStatus = 'healthy';
  let tradeDetail = 'Active execution tape receiving recent prints.';
  if (!connectionOnline) {
    tradeStatus = 'disconnected';
    tradeDetail = 'Trade feed disconnected.';
  } else if (tradeFeedError) {
    tradeStatus = 'degraded';
    tradeDetail = 'Trade endpoint degraded; other panels continue independently.';
  } else if (tradeAge === null) {
    tradeStatus = 'inactive_ok';
    tradeDetail = 'No trades recorded yet in this window. An inactive tape alone does not indicate a dead connection.';
  } else if (tradeAge > settings.tradeInactivitySeconds) {
    tradeStatus = 'inactive_ok';
    tradeDetail = `Last print ${tradeAge}s ago. Quiet tape alone is not proof of a disconnected feed.`;
  }

  return [
    {
      feed: 'decision',
      label: 'Decision engine',
      source: decisionSource || 'Unavailable',
      sourceTimestampUtc: decisionTimestampUtc,
      receivedAtUtc: decisionReceivedUtc,
      ageSeconds: decisionAge,
      thresholdSeconds: settings.decisionTimeoutSeconds,
      status: decisionStatus,
      detail: decisionDetail,
    },
    {
      feed: 'candles',
      label: '1m Candles',
      source: candleSource || 'Unavailable',
      sourceTimestampUtc: candleTimestampUtc,
      receivedAtUtc: candleReceivedUtc,
      ageSeconds: candleAge,
      thresholdSeconds: settings.candleTimeoutSeconds,
      status: candleStatus,
      detail: candleDetail,
    },
    {
      feed: 'trades',
      label: 'Trade tape',
      source: tradeSource || 'Unavailable',
      sourceTimestampUtc: tradeTimestampUtc,
      receivedAtUtc: tradeReceivedUtc,
      ageSeconds: tradeAge,
      thresholdSeconds: settings.tradeInactivitySeconds,
      status: tradeStatus,
      detail: tradeDetail,
    },
  ];
}

export function summarizeConnectionHealth(feeds: FeedHealthEntry[]): {
  status: 'healthy' | 'stale' | 'degraded' | 'disconnected';
  label: string;
} {
  const decision = feeds.find((f) => f.feed === 'decision');
  if (!decision || decision.status === 'disconnected') {
    return { status: 'disconnected', label: 'Disconnected' };
  }
  if (decision.status === 'stale') {
    return { status: 'stale', label: 'Decision stale' };
  }
  if (decision.status === 'unavailable') {
    return { status: 'degraded', label: 'Awaiting report' };
  }
  const hasOtherDegraded = feeds.some(
    (f) => f.feed !== 'decision' && (f.status === 'stale' || f.status === 'degraded' || f.status === 'disconnected')
  );
  if (hasOtherDegraded) {
    return { status: 'degraded', label: 'Partial feed' };
  }
  return { status: 'healthy', label: 'Feeds nominal' };
}
