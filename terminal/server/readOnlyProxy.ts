import express from 'express';
import type { Request, Response } from 'express';
import net from 'node:net';

export const ALLOWED_BRIDGE_ENDPOINTS = [
  '/v1/decision/latest',
  '/v1/candles?interval=1m',
  '/v1/trades',
  '/v1/health',
] as const;

const MAX_RESPONSE_BYTES = 2 * 1024 * 1024; // 2 MB bounded payload
const UPSTREAM_TIMEOUT_MS = 5000;
const TICKER_REGEX = /^[A-Z0-9-]{3,48}$/;

export interface BridgeConfig {
  configured: boolean;
  enabled: boolean;
  sharedPreviewBlocked: boolean;
  origin: string | null;
  originHost: string | null;
  token: string | null;
  reason: string;
}

/**
 * Checks whether a hostname or IP literal resolves to a private, loopback, or link-local address.
 */
export function isBlockedHost(hostname: string): boolean {
  const host = hostname.toLowerCase().replace(/^\[|\]$/g, '');
  if (
    host === 'localhost' ||
    host.endsWith('.localhost') ||
    host.endsWith('.local') ||
    host.endsWith('.internal') ||
    host === '0.0.0.0' ||
    host === '::1' ||
    host === '::'
  ) {
    return true;
  }

  const ipType = net.isIP(host);
  if (ipType === 4) {
    const parts = host.split('.').map(Number);
    const [a, b] = parts;
    if (a === 127) return true; // 127.0.0.0/8 loopback
    if (a === 10) return true; // 10.0.0.0/8 private
    if (a === 172 && b >= 16 && b <= 31) return true; // 172.16.0.0/12 private
    if (a === 192 && b === 168) return true; // 192.168.0.0/16 private
    if (a === 169 && b === 254) return true; // 169.254.0.0/16 link-local / cloud metadata
    if (a === 0) return true; // 0.0.0.0/8
    if (a === 100 && b >= 64 && b <= 127) return true; // CGNAT 100.64.0.0/10
  } else if (ipType === 6) {
    if (
      host === '::1' ||
      host.startsWith('fc') ||
      host.startsWith('fd') ||
      host.startsWith('fe80') ||
      host.startsWith('::ffff:127.') ||
      host.startsWith('::ffff:10.') ||
      host.startsWith('::ffff:192.168.') ||
      host.startsWith('::ffff:169.254.')
    ) {
      return true;
    }
  }

  return false;
}

/**
 * Validates BTC_BRIDGE_URL strictly as a trusted HTTPS origin with no credentials, path, or private host.
 */
export function validateBridgeOrigin(rawUrl: string | undefined): {
  valid: boolean;
  origin: string | null;
  host: string | null;
  error: string | null;
} {
  if (!rawUrl || !rawUrl.trim()) {
    return { valid: false, origin: null, host: null, error: 'BTC_BRIDGE_URL is not configured.' };
  }

  let parsed: URL;
  try {
    parsed = new URL(rawUrl.trim());
  } catch {
    return { valid: false, origin: null, host: null, error: 'BTC_BRIDGE_URL is not a valid URL.' };
  }

  if (parsed.protocol !== 'https:') {
    return {
      valid: false,
      origin: null,
      host: null,
      error: 'BTC_BRIDGE_URL must use https:// (unencrypted HTTP is rejected).',
    };
  }

  if (parsed.username || parsed.password) {
    return {
      valid: false,
      origin: null,
      host: null,
      error: 'BTC_BRIDGE_URL must not embed credentials in the URL.',
    };
  }

  if (isBlockedHost(parsed.hostname)) {
    return {
      valid: false,
      origin: null,
      host: null,
      error: 'BTC_BRIDGE_URL cannot target loopback, localhost, link-local, or private network hosts.',
    };
  }

  return {
    valid: true,
    origin: parsed.origin,
    host: parsed.host,
    error: null,
  };
}

export function resolveBridgeConfig(env: NodeJS.ProcessEnv = process.env): BridgeConfig {
  const rawUrl = env.BTC_BRIDGE_URL?.trim() ?? '';
  const token = env.BTC_BRIDGE_TOKEN?.trim() || null;
  const appUrl = env.APP_URL?.trim() ?? '';
  const isSharedPreview = appUrl.includes('ais-pre-') || env.BTC_SHARED_PREVIEW === 'true';
  const allowSharedPreview = env.BTC_BRIDGE_ENABLE_SHARED_PREVIEW === 'true';

  if (!rawUrl) {
    return {
      configured: false,
      enabled: false,
      sharedPreviewBlocked: false,
      origin: null,
      originHost: null,
      token: null,
      reason:
        'Connected read-only mode is disabled because server secret BTC_BRIDGE_URL is not configured. Demo and Local Replay modes require no credentials.',
    };
  }

  const originCheck = validateBridgeOrigin(rawUrl);
  if (!originCheck.valid || !originCheck.origin) {
    return {
      configured: false,
      enabled: false,
      sharedPreviewBlocked: false,
      origin: null,
      originHost: null,
      token: null,
      reason: `Connected mode disabled: ${originCheck.error}`,
    };
  }

  if (isSharedPreview && !allowSharedPreview) {
    return {
      configured: true,
      enabled: false,
      sharedPreviewBlocked: true,
      origin: originCheck.origin,
      originHost: originCheck.host,
      token: null,
      reason:
        'Connected mode is disabled in shared previews unless access is protected and BTC_BRIDGE_ENABLE_SHARED_PREVIEW=true is explicitly set.',
    };
  }

  return {
    configured: true,
    enabled: true,
    sharedPreviewBlocked: false,
    origin: originCheck.origin,
    originHost: originCheck.host,
    token,
    reason: `Read-only bridge active for trusted HTTPS host ${originCheck.host}.`,
  };
}

export function validateCandlesQuery(query: Record<string, unknown>): {
  ok: boolean;
  searchParams?: URLSearchParams;
  error?: string;
} {
  const interval = typeof query.interval === 'string' ? query.interval : '1m';
  if (interval !== '1m') {
    return { ok: false, error: 'Only interval=1m is supported.' };
  }
  const params = new URLSearchParams({ interval: '1m' });
  if (query.limit !== undefined) {
    const parsedLimit = Number(query.limit);
    if (!Number.isInteger(parsedLimit) || parsedLimit < 1 || parsedLimit > 240) {
      return { ok: false, error: 'Query parameter limit must be an integer between 1 and 240.' };
    }
    params.set('limit', String(parsedLimit));
  }
  return { ok: true, searchParams: params };
}

export function validateTradesQuery(query: Record<string, unknown>): {
  ok: boolean;
  searchParams?: URLSearchParams;
  error?: string;
} {
  const params = new URLSearchParams();
  if (query.ticker !== undefined && query.ticker !== '') {
    if (typeof query.ticker !== 'string' || !TICKER_REGEX.test(query.ticker)) {
      return { ok: false, error: 'Invalid contract ticker format.' };
    }
    params.set('ticker', query.ticker);
  }
  if (query.limit !== undefined) {
    const parsedLimit = Number(query.limit);
    if (!Number.isInteger(parsedLimit) || parsedLimit < 1 || parsedLimit > 200) {
      return { ok: false, error: 'Query parameter limit must be an integer between 1 and 200.' };
    }
    params.set('limit', String(parsedLimit));
  }
  return { ok: true, searchParams: params };
}

export function createRateLimiter(options?: { windowMs?: number; maxRequests?: number }) {
  const windowMs = options?.windowMs ?? 60_000;
  const maxRequests = options?.maxRequests ?? 120;
  const buckets = new Map<string, { count: number; resetAt: number }>();

  return {
    allow(key: string, nowMs = Date.now()): boolean {
      const existing = buckets.get(key);
      if (!existing || nowMs >= existing.resetAt) {
        buckets.set(key, { count: 1, resetAt: nowMs + windowMs });
        return true;
      }
      if (existing.count >= maxRequests) {
        return false;
      }
      existing.count += 1;
      return true;
    },
  };
}

export function redactUpstreamError(statusCode?: number): string {
  if (statusCode === 401 || statusCode === 403) {
    return 'Upstream bridge rejected authorization (credentials redacted).';
  }
  if (statusCode === 404) {
    return 'Requested read-only endpoint was not found on the configured bridge.';
  }
  if (statusCode === 429) {
    return 'Upstream bridge rate limit reached; backing off.';
  }
  if (statusCode && statusCode >= 500) {
    return 'Upstream bridge reported an internal error.';
  }
  return 'Unable to retrieve read-only data from configured bridge.';
}

export async function readBoundedText(response: globalThis.Response, maxBytes: number): Promise<string> {
  const contentLength = response.headers.get('content-length');
  if (contentLength && Number(contentLength) > maxBytes) {
    throw new Error('PAYLOAD_TOO_LARGE');
  }
  const reader = response.body?.getReader();
  if (!reader) {
    const txt = await response.text();
    if (Buffer.byteLength(txt, 'utf8') > maxBytes) throw new Error('PAYLOAD_TOO_LARGE');
    return txt;
  }

  const chunks: Uint8Array[] = [];
  let total = 0;
  while (true) {
    const { done, value } = await reader.read();
    if (done) break;
    if (value) {
      total += value.byteLength;
      if (total > maxBytes) {
        await reader.cancel();
        throw new Error('PAYLOAD_TOO_LARGE');
      }
      chunks.push(value);
    }
  }
  return Buffer.concat(chunks).toString('utf8');
}

export function createReadOnlyBridgeRouter(env: NodeJS.ProcessEnv = process.env) {
  const router = express.Router();
  const limiter = createRateLimiter({ windowMs: 60_000, maxRequests: 120 });

  router.use((req: Request, res: Response, next) => {
    if (req.method !== 'GET') {
      res.status(405).json({ error: 'Read-only proxy accepts GET requests only.' });
      return;
    }
    const clientKey = req.ip || 'unknown';
    if (!limiter.allow(clientKey)) {
      res.status(429).json({ error: 'Rate limit exceeded. Slow down polling.' });
      return;
    }
    next();
  });

  router.get('/status', (_req: Request, res: Response) => {
    const cfg = resolveBridgeConfig(env);
    res.json({
      configured: cfg.configured,
      enabled: cfg.enabled,
      sharedPreviewBlocked: cfg.sharedPreviewBlocked,
      reason: cfg.reason,
      allowedEndpoints: [...ALLOWED_BRIDGE_ENDPOINTS],
      configuredOriginHost: cfg.originHost,
    });
  });

  async function proxyFixedPath(
    fixedPath: '/v1/decision/latest' | '/v1/candles' | '/v1/trades' | '/v1/health',
    searchParams: URLSearchParams | undefined,
    res: Response
  ) {
    const cfg = resolveBridgeConfig(env);
    if (!cfg.enabled || !cfg.origin) {
      res.status(503).json({ error: cfg.reason });
      return;
    }

    const url = new URL(fixedPath, cfg.origin);
    if (searchParams) {
      for (const [k, v] of searchParams.entries()) {
        url.searchParams.set(k, v);
      }
    }

    const controller = new AbortController();
    const timeout = setTimeout(() => controller.abort(), UPSTREAM_TIMEOUT_MS);

    try {
      const headers: Record<string, string> = {
        Accept: 'application/json',
        'User-Agent': 'BTC15-ReadOnly-Terminal/1.0',
      };
      if (cfg.token) {
        headers.Authorization = `Bearer ${cfg.token}`;
      }

      const upstreamRes = await fetch(url.toString(), {
        method: 'GET',
        headers,
        redirect: 'error', // Disallow redirects strictly
        signal: controller.signal,
      });

      if (!upstreamRes.ok) {
        res.status(502).json({ error: redactUpstreamError(upstreamRes.status) });
        return;
      }

      const bodyText = await readBoundedText(upstreamRes, MAX_RESPONSE_BYTES);
      let parsed: unknown;
      try {
        parsed = JSON.parse(bodyText);
      } catch {
        res.status(502).json({ error: 'Upstream bridge returned non-JSON payload.' });
        return;
      }

      // Hard server-side guardrail: never pass through a decision report that enables execution
      if (
        fixedPath === '/v1/decision/latest' &&
        parsed &&
        typeof parsed === 'object' &&
        (parsed as Record<string, unknown>).approved_for_execution === true
      ) {
        res.status(422).json({
          error: 'Rejected upstream decision report: approved_for_execution=true is prohibited.',
        });
        return;
      }

      res.setHeader('Cache-Control', 'no-store');
      res.json(parsed);
    } catch (err) {
      if (err instanceof Error && err.message === 'PAYLOAD_TOO_LARGE') {
        res.status(502).json({ error: 'Upstream bridge payload exceeded 2 MB safety limit.' });
        return;
      }
      res.status(502).json({ error: redactUpstreamError() });
    } finally {
      clearTimeout(timeout);
    }
  }

  router.get('/decision/latest', (_req: Request, res: Response) => {
    void proxyFixedPath('/v1/decision/latest', undefined, res);
  });

  router.get('/candles', (req: Request, res: Response) => {
    const check = validateCandlesQuery(req.query as Record<string, unknown>);
    if (!check.ok) {
      res.status(400).json({ error: check.error });
      return;
    }
    void proxyFixedPath('/v1/candles', check.searchParams, res);
  });

  router.get('/trades', (req: Request, res: Response) => {
    const check = validateTradesQuery(req.query as Record<string, unknown>);
    if (!check.ok) {
      res.status(400).json({ error: check.error });
      return;
    }
    void proxyFixedPath('/v1/trades', check.searchParams, res);
  });

  router.get('/health', (_req: Request, res: Response) => {
    void proxyFixedPath('/v1/health', undefined, res);
  });

  // Explicitly block any other path under /api/bridge/*
  router.use((_req: Request, res: Response) => {
    res.status(404).json({ error: 'Unknown read-only bridge endpoint.' });
  });

  return router;
}
