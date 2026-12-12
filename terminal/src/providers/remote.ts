import type { BridgeStatusResponse, Candle, RawDecisionReport, TradeRecord } from '../domain/types';

export interface RemoteBridgeHealthPayload {
  decision_timestamp_utc?: string | null;
  candles_timestamp_utc?: string | null;
  trades_timestamp_utc?: string | null;
  status?: string;
}

export interface RemoteFetchResult<T> {
  ok: boolean;
  data: T | null;
  receivedAtUtc: string;
  error: string | null;
  statusCode: number;
}

async function fetchBridgeJson<T>(path: string, signal?: AbortSignal): Promise<RemoteFetchResult<T>> {
  const receivedAtUtc = new Date().toISOString();
  try {
    const res = await fetch(path, {
      method: 'GET',
      headers: { Accept: 'application/json' },
      signal,
    });
    const text = await res.text();
    let parsed: unknown = null;
    try {
      parsed = text ? JSON.parse(text) : null;
    } catch {
      parsed = null;
    }

    if (!res.ok) {
      const msg =
        parsed && typeof parsed === 'object' && 'error' in parsed && typeof (parsed as Record<string, unknown>).error === 'string'
          ? (parsed as Record<string, string>).error
          : `Bridge returned HTTP ${res.status}.`;
      return { ok: false, data: null, receivedAtUtc, error: msg, statusCode: res.status };
    }

    return { ok: true, data: parsed as T, receivedAtUtc, error: null, statusCode: res.status };
  } catch (err) {
    const message =
      err instanceof Error && err.name === 'AbortError'
        ? 'Request timed out or aborted.'
        : 'Unable to reach same-origin read-only bridge API.';
    return { ok: false, data: null, receivedAtUtc, error: message, statusCode: 0 };
  }
}

export async function fetchBridgeStatus(signal?: AbortSignal): Promise<BridgeStatusResponse> {
  const res = await fetchBridgeJson<BridgeStatusResponse>('/api/bridge/status', signal);
  if (res.ok && res.data) return res.data;
  return {
    statusUnavailable: true,
    configured: false,
    enabled: false,
    sharedPreviewBlocked: false,
    reason: res.error ?? 'Bridge status endpoint unavailable.',
    allowedEndpoints: [
      '/v1/decision/latest',
      '/v1/candles?interval=1m',
      '/v1/trades',
      '/v1/health',
    ],
    configuredOriginHost: null,
  };
}

export async function fetchRemoteDecision(
  signal?: AbortSignal
): Promise<RemoteFetchResult<RawDecisionReport>> {
  return fetchBridgeJson<RawDecisionReport>('/api/bridge/decision/latest', signal);
}

export async function fetchRemoteCandles(
  limit = 90,
  signal?: AbortSignal
): Promise<RemoteFetchResult<{ candles: Candle[]; source?: string }>> {
  const safeLimit = Math.max(10, Math.min(240, Math.floor(limit)));
  return fetchBridgeJson<{ candles: Candle[]; source?: string }>(
    `/api/bridge/candles?interval=1m&limit=${safeLimit}`,
    signal
  );
}

export async function fetchRemoteTrades(
  ticker?: string | null,
  signal?: AbortSignal
): Promise<RemoteFetchResult<{ trades: TradeRecord[]; source?: string }>> {
  const params = new URLSearchParams();
  if (ticker) params.set('ticker', ticker);
  const qs = params.toString();
  return fetchBridgeJson<{ trades: TradeRecord[]; source?: string }>(
    `/api/bridge/trades${qs ? `?${qs}` : ''}`,
    signal
  );
}

export async function fetchRemoteHealth(
  signal?: AbortSignal
): Promise<RemoteFetchResult<RemoteBridgeHealthPayload>> {
  return fetchBridgeJson<RemoteBridgeHealthPayload>('/api/bridge/health', signal);
}

/**
 * Exponential backoff calculator for connected polling failures (capped at 60s).
 */
export function computeBackoffMs(baseSeconds: number, consecutiveFailures: number): number {
  const baseMs = Math.max(5, baseSeconds) * 1000;
  if (consecutiveFailures <= 0) return baseMs;
  const multiplier = Math.min(8, Math.pow(2, consecutiveFailures));
  return Math.min(60_000, baseMs * multiplier);
}

export function fetchLocalHistory(signal: AbortSignal) {
  return fetchBridgeJson<{ decisions: RawDecisionReport[] }>('/api/bridge/history', signal);
}
