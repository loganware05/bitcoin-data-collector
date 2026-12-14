import { parseResearch } from './research';
import { parseBooks, visibleBooks } from './depth';
import { parseUtcMs } from './clock';
import { deduplicateTrades } from './trades';
import type {
  AppView,
  Candle,
  EvaluatedDecision,
  ExportedWindowArtifact,
  ImportValidationResult,
  RawDecisionReport,
  RecordProvenance,
  ReplayBundle,
  TradeRecord,
  TimedBook,
  WindowOutcomeRecord,
} from './types';

export const MAX_IMPORT_BYTES = 5 * 1024 * 1024; // 5 MB

function asFiniteNumberOrNull(v: unknown): number | null {
  if (v === null || v === undefined) return null;
  return typeof v === 'number' && Number.isFinite(v) ? v : null;
}

function asStringOrNull(v: unknown): string | null {
  return typeof v === 'string' && v.trim().length > 0 ? v.trim() : null;
}

/**
 * Validates and normalizes a single raw decision report object.
 * Rejects malformed schema or reports with approved_for_execution === true.
 */
export function validateRawDecisionReport(
  input: unknown
): { ok: true; report: RawDecisionReport } | { ok: false; reason: string } {
  if (!input || typeof input !== 'object' || Array.isArray(input)) {
    return { ok: false, reason: 'Row is not a JSON object.' };
  }
  const obj = input as Record<string, unknown>;

  const ticker = asStringOrNull(obj.contract_ticker);
  const timestamp = asStringOrNull(obj.timestamp);
  const openTime = asStringOrNull(obj.open_time_utc);
  const closeTime = asStringOrNull(obj.close_time_utc);

  if (!ticker) return { ok: false, reason: 'Missing required string field: contract_ticker.' };
  if (!timestamp || parseUtcMs(timestamp) === null) {
    return { ok: false, reason: 'Missing or invalid ISO timestamp.' };
  }
  if (!openTime || parseUtcMs(openTime) === null) {
    return { ok: false, reason: 'Missing or invalid open_time_utc.' };
  }
  if (!closeTime || parseUtcMs(closeTime) === null) {
    return { ok: false, reason: 'Missing or invalid close_time_utc.' };
  }
  if (obj.approved_for_execution === true) {
    return {
      ok: false,
      reason: 'Rejected: approved_for_execution=true is prohibited in paper-only mode.',
    };
  }

  const recommendation = asStringOrNull(obj.recommendation) ?? 'NO TRADE';
  const drivers = Array.isArray(obj.drivers)
    ? obj.drivers.filter((d): d is string => typeof d === 'string')
    : [];

  const report: RawDecisionReport = {
    series: asStringOrNull(obj.series) ?? 'KXBTC15M',
    contract_ticker: ticker,
    event_ticker: asStringOrNull(obj.event_ticker) ?? ticker,
    title: asStringOrNull(obj.title) ?? 'Imported KXBTC15M window',
    open_time_utc: openTime,
    close_time_utc: closeTime,
    timestamp,
    time_remaining_seconds: asFiniteNumberOrNull(obj.time_remaining_seconds),
    target_price: asFiniteNumberOrNull(obj.target_price),
    settlement_index: asFiniteNumberOrNull(obj.settlement_index),
    settlement_index_source: asStringOrNull(obj.settlement_index_source),
    spot_price: asFiniteNumberOrNull(obj.spot_price),
    spot_source: asStringOrNull(obj.spot_source),
    model_probability_up: asFiniteNumberOrNull(obj.model_probability_up),
    model_probability_down: asFiniteNumberOrNull(obj.model_probability_down),
    yes_bid: asFiniteNumberOrNull(obj.yes_bid),
    yes_ask: asFiniteNumberOrNull(obj.yes_ask),
    no_bid: asFiniteNumberOrNull(obj.no_bid),
    no_ask: asFiniteNumberOrNull(obj.no_ask),
    bid_ask_spread: asFiniteNumberOrNull(obj.bid_ask_spread),
    fee_per_contract: asFiniteNumberOrNull(obj.fee_per_contract),
    yes_net_edge: asFiniteNumberOrNull(obj.yes_net_edge),
    no_net_edge: asFiniteNumberOrNull(obj.no_net_edge),
    net_edge: asFiniteNumberOrNull(obj.net_edge),
    liquidity_score: asFiniteNumberOrNull(obj.liquidity_score),
    forecast_confidence: asFiniteNumberOrNull(obj.forecast_confidence),
    recommendation,
    reason: typeof obj.reason === 'string' ? obj.reason : 'No reason supplied.',
    drivers,
    approved_for_execution: false,
    counts_as_edge_evidence: obj.counts_as_edge_evidence === true,
    paper_plan:
      obj.paper_plan && typeof obj.paper_plan === 'object' && !Array.isArray(obj.paper_plan)
        ? (obj.paper_plan as RawDecisionReport['paper_plan'])
        : null,
    engine_levels: Array.isArray(obj.engine_levels)
      ? (obj.engine_levels as RawDecisionReport['engine_levels'])
      : undefined,
  };

  return { ok: true, report };
}

/** Decode the Python monitor envelope at both the server and local import boundary. */
export function monitorReports(input: unknown, cutoff = Infinity): RawDecisionReport[] | null {
  if (!input || typeof input !== 'object') return null;
  const tick = input as Record<string, unknown>;
  if (tick.series !== 'KXBTC15M' || tick.approved_for_execution !== false ||
      !Array.isArray(tick.decisions) || tick.decisions.length > 32 ||
      tick.count !== tick.decisions.length || typeof tick.timestamp !== 'string' ||
      parseUtcMs(tick.timestamp) === null || Date.parse(tick.timestamp) > cutoff ||
      !/(Z|[+-]00:00)$/.test(tick.timestamp)) return null;

  const rows: RawDecisionReport[] = [];
  for (const raw of tick.decisions) {
    const result = validateRawDecisionReport(raw);
    if (!result.ok || raw.approved_for_execution !== false || raw.series !== 'KXBTC15M') return null;
    const report = result.report;
    const open = Date.parse(report.open_time_utc);
    const close = Date.parse(report.close_time_utc);
    const timestamp = Date.parse(report.timestamp);
    if (!/^KXBTC15M-[A-Z0-9.-]{1,48}$/.test(report.contract_ticker) ||
        !['BUY YES', 'BUY NO', 'NO TRADE'].includes(raw.recommendation) ||
        ![report.timestamp, report.open_time_utc, report.close_time_utc].every(
          iso => /(Z|[+-]00:00)$/.test(iso)) ||
        close - open !== 900_000 || timestamp < open || timestamp >= close ||
        timestamp > Date.parse(tick.timestamp)) return null;
    // Optional imported-bundle metadata is outside the Python monitor contract.
    delete report.engine_levels;
    delete report.paper_plan;
    rows.push(report);
  }
  return rows;
}

function validateCandle(input: unknown): Candle | null {
  if (!input || typeof input !== 'object' || Array.isArray(input)) return null;
  const o = input as Record<string, unknown>;
  const timeUtc = asStringOrNull(o.time_utc) ?? asStringOrNull(o.timestamp);
  const ms = timeUtc ? parseUtcMs(timeUtc) : null;
  if (ms === null) return null;
  const open = asFiniteNumberOrNull(o.open);
  const high = asFiniteNumberOrNull(o.high);
  const low = asFiniteNumberOrNull(o.low);
  const close = asFiniteNumberOrNull(o.close);
  const volume = asFiniteNumberOrNull(o.volume) ?? 0;
  if (open === null || high === null || low === null || close === null) return null;
  if (high < low) return null;
  return {
    time_utc: new Date(ms).toISOString(),
    time_sec: Math.floor(ms / 1000),
    open,
    high,
    low,
    close,
    volume: Math.max(0, volume),
    source: asStringOrNull(o.source) ?? 'imported',
  };
}

function validateTrade(input: unknown): TradeRecord | null {
  if (!input || typeof input !== 'object' || Array.isArray(input)) return null;
  const o = input as Record<string, unknown>;
  const ts = asStringOrNull(o.timestamp);
  const ms = ts ? parseUtcMs(ts) : null;
  if (ms === null) return null;
  const price = asFiniteNumberOrNull(o.price);
  const quantity = asFiniteNumberOrNull(o.quantity);
  if (price === null || quantity === null || quantity <= 0) return null;
  const rawSide = typeof o.side === 'string' ? o.side.toUpperCase() : 'UNKNOWN';
  const side: TradeRecord['side'] =
    rawSide === 'YES' || rawSide === 'NO' || rawSide === 'BUY' || rawSide === 'SELL'
      ? rawSide
      : 'UNKNOWN';
  const venueKind: TradeRecord['venue_kind'] =
    o.venue_kind === 'btc_exchange' ? 'btc_exchange' : 'kalshi_contract';

  return {
    trade_id: asStringOrNull(o.trade_id) ?? `imp-${ms}-${price}-${quantity}`,
    timestamp: new Date(ms).toISOString(),
    time_sec: Math.floor(ms / 1000),
    contract_ticker: asStringOrNull(o.contract_ticker),
    venue: asStringOrNull(o.venue) ?? (venueKind === 'kalshi_contract' ? 'Kalshi' : 'BTC Spot'),
    venue_kind: venueKind,
    side,
    price,
    quantity,
    source: asStringOrNull(o.source) ?? 'imported',
  };
}

/**
 * Parses and validates imported text (single report JSON, JSON array, JSONL,
 * btc15.bundle.v1, or btc15.window_export.v1).
 * Never generates fake candles or fake trades when absent.
 */
export function parseImportedContent(params: {
  fileName: string;
  content: string;
  byteLength?: number;
}): ImportValidationResult {
  const { fileName, content, byteLength = new TextEncoder().encode(content).length } = params;
  const rejectedRows: Array<{ index: number; reason: string }> = [];
  const warnings: string[] = [];

  const lowerName = fileName.toLowerCase();
  if (!lowerName.endsWith('.json') && !lowerName.endsWith('.jsonl') && !lowerName.endsWith('.ndjson')) {
    return {
      bundle: null,
      acceptedDecisions: 0,
      acceptedCandles: 0,
      acceptedTrades: 0,
      rejectedRows: [],
      warnings: [],
      error: 'Unsupported file type. Upload a .json, .jsonl, or .ndjson file.',
    };
  }

  if (byteLength > MAX_IMPORT_BYTES) {
    return {
      bundle: null,
      acceptedDecisions: 0,
      acceptedCandles: 0,
      acceptedTrades: 0,
      rejectedRows: [],
      warnings: [],
      error: `File exceeds ${(MAX_IMPORT_BYTES / (1024 * 1024)).toFixed(0)} MB safety limit.`,
    };
  }

  const trimmed = content.trim();
  if (!trimmed) {
    return {
      bundle: null,
      acceptedDecisions: 0,
      acceptedCandles: 0,
      acceptedTrades: 0,
      rejectedRows: [],
      warnings: [],
      error: 'File is empty.',
    };
  }

  let research: ReplayBundle['research'];
  let rawDecisions: unknown[] = [];
  let rawCandles: unknown[] = [];
  let rawBooks: unknown[] = [];
  let rawTrades: unknown[] = [];
  let rawOutcomes: unknown[] = [];
  let label = fileName;

  let parsedAsJson = false;
  try {
    const parsed = JSON.parse(trimmed);
    parsedAsJson = true;

    if (Array.isArray(parsed)) {
      rawDecisions = parsed;
    } else if (parsed && typeof parsed === 'object') {
      const obj = parsed as Record<string, unknown>;
      if (obj.research) {
        try { research = parseResearch(obj.research); }
        catch { warnings.push('Research attachment ignored.'); }
      }
      if (obj.approved_for_execution === true) {
        rawDecisions = [obj];
      } else if (obj.schema_version === 'btc15.window_export.v1') {
        label = typeof (obj.provenance as Record<string, unknown> | undefined)?.label === 'string'
          ? `${fileName} (re-imported export)`
          : fileName;
        if (Array.isArray(obj.window_decisions) && obj.window_decisions.length > 0) {
          rawDecisions = obj.window_decisions;
        } else if (obj.raw_decision) {
          rawDecisions = [obj.raw_decision];
        }
        if (Array.isArray(obj.window_candles)) rawCandles = obj.window_candles;
        if (Array.isArray(obj.window_books)) rawBooks = obj.window_books;
        if (Array.isArray(obj.window_trades)) rawTrades = obj.window_trades;
      } else if (Array.isArray(obj.decisions) && ('series' in obj || 'count' in obj || 'approved_for_execution' in obj)) {
        rawDecisions = [obj];
      } else if (Array.isArray(obj.decisions)) {
        rawDecisions = obj.decisions;
        if (Array.isArray(obj.candles)) rawCandles = obj.candles;
        if (Array.isArray(obj.books)) rawBooks = obj.books;
        if (Array.isArray(obj.trades)) rawTrades = obj.trades;
        if (Array.isArray(obj.outcomes)) rawOutcomes = obj.outcomes;
        if (typeof obj.label === 'string' && obj.label.trim()) label = obj.label.trim();
      } else {
        // Single raw decision report
        rawDecisions = [obj];
      }
    } else {
      return {
        bundle: null,
        acceptedDecisions: 0,
        acceptedCandles: 0,
        acceptedTrades: 0,
        rejectedRows: [],
        warnings: [],
        error: 'JSON root must be an object or array.',
      };
    }
  } catch {
    // Fallback to JSONL line-by-line parsing
    const lines = trimmed.split(/\r?\n/);
    lines.forEach((line, idx) => {
      const s = line.trim();
      if (!s) return;
      try {
        rawDecisions.push(JSON.parse(s));
      } catch {
        rejectedRows.push({ index: idx + 1, reason: 'Invalid JSONL syntax on line.' });
      }
    });
  }

  // Validate and deduplicate decisions by (contract_ticker, timestamp)
  const dedupMap = new Map<string, RawDecisionReport>();
  const rows = rawDecisions.flatMap((row, idx) => {
    if (!row || typeof row !== 'object' || !('decisions' in row)) return [row];
    const reports = monitorReports(row);
    if (!reports) rejectedRows.push({ index: idx + 1, reason: 'Invalid or unsafe paper monitor tick.' });
    return reports ?? [];
  });
  rows.forEach((row, idx) => {
    const res = validateRawDecisionReport(row);
    if (!res.ok) {
      rejectedRows.push({ index: idx + 1, reason: res.reason });
      return;
    }
    const key = `${res.report.contract_ticker}::${res.report.timestamp}`;
    if (!dedupMap.has(key)) {
      dedupMap.set(key, res.report);
    }
  });

  const decisions = Array.from(dedupMap.values()).sort(
    (a, b) => Date.parse(a.timestamp) - Date.parse(b.timestamp)
  );

  // Validate candles & deduplicate by time_sec
  const candleMap = new Map<number, Candle>();
  rawCandles.forEach((row, idx) => {
    const c = validateCandle(row);
    if (!c) {
      rejectedRows.push({ index: idx + 1, reason: 'Invalid candle row skipped.' });
      return;
    }
    candleMap.set(c.time_sec, c);
  });
  const candles = Array.from(candleMap.values()).sort((a, b) => a.time_sec - b.time_sec);

  // Validate trades & deduplicate
  const validTrades: TradeRecord[] = [];
  rawTrades.forEach((row, idx) => {
    const t = validateTrade(row);
    if (!t) {
      rejectedRows.push({ index: idx + 1, reason: 'Invalid trade row skipped.' });
      return;
    }
    validTrades.push(t);
  });
  const trades = deduplicateTrades(validTrades);

  if (decisions.length === 0) {
    return {
      bundle: null,
      acceptedDecisions: 0,
      acceptedCandles: candles.length,
      acceptedTrades: trades.length,
      rejectedRows,
      warnings,
      error: parsedAsJson
        ? 'No valid decision reports found in file.'
        : 'Could not parse any valid decision rows from JSONL.',
    };
  }

  const candlesMode: ReplayBundle['candlesMode'] =
    candles.length > 0 ? 'ohlcv' : 'sampled_decisions_only';

  if (candles.length === 0 && !rawBooks.length) {
    warnings.push(
      'No candles included in import. Chart displays sampled settlement reference points with gaps rather than fabricating OHLCV bars.'
    );
  }
  if (trades.length === 0 && !rawBooks.length) {
    warnings.push('No trades included in import. Trade tape remains empty rather than fabricating fills.');
  }

  const outcomes = new Map<string, WindowOutcomeRecord | null>();
  const expectedClose = new Map(decisions.map(d => [d.contract_ticker, Date.parse(d.close_time_utc)]));
  rawOutcomes.forEach((raw, index) => {
    const o = raw as WindowOutcomeRecord;
    const ticker = o?.contract_ticker;
    const closed = o?.exit_status === 'closed';
    const missing = o?.exit_status === 'missing_market';
    const invalid = !ticker || typeof ticker !== 'string' || parseUtcMs(o.close_time_utc) === null ||
      !['YES', 'NO', 'MISSING', 'UNRESOLVED'].includes(o.outcome) ||
      !['closed', 'unresolved', 'no_trade', 'missing_market'].includes(o.exit_status) ||
      missing !== (o.outcome === 'MISSING') ||
      (!missing && !expectedClose.has(ticker)) ||
      (expectedClose.has(ticker) && expectedClose.get(ticker) !== Date.parse(o.close_time_utc)) ||
      (closed && (!Number.isFinite(o.paper_closed_pnl) || o.outcome === 'UNRESOLVED'));
    if (invalid || outcomes.has(ticker)) {
      if (outcomes.has(ticker)) outcomes.set(ticker, null);
      rejectedRows.push({ index: index + 1, reason: 'Invalid, duplicate or unmatched paper outcome.' });
      return;
    }
    outcomes.set(ticker, { contract_ticker: ticker, close_time_utc: o.close_time_utc, outcome: o.outcome,
      exit_status: o.exit_status, settlement_price: asFiniteNumberOrNull(o.settlement_price),
      paper_closed_pnl: closed ? o.paper_closed_pnl : null });
  });

  const books = parseBooks(rawBooks, decisions);
  if (books.length < rawBooks.length) warnings.push('Skipped invalid, unmatched or duplicate depth records.');
  const bundle: ReplayBundle = {
    ...(research && {research}),
    books,
    schema_version: 'btc15.bundle.v1',
    provenance: 'imported',
    label,
    imported_at_utc: new Date().toISOString(),
    decisions,
    candles,
    trades,
    outcomes: [...outcomes.values()].filter((o): o is WindowOutcomeRecord => !!o),
    candlesMode,
  };

  return {
    bundle,
    acceptedDecisions: decisions.length,
    acceptedCandles: candles.length,
    acceptedTrades: trades.length,
    rejectedRows,
    warnings,
    error: null,
  };
}

/**
 * Builds a versioned, credential-free JSON export of the selected window for NorthStar review.
 */
export function buildWindowExportArtifact(params: {
  provenance: RecordProvenance;
  view: AppView;
  label: string;
  clockMs: number;
  evaluated: EvaluatedDecision;
  allDecisions: RawDecisionReport[];
  allCandles: Candle[];
  allTrades: TradeRecord[];
  allBooks?: TimedBook[];
}): ExportedWindowArtifact {
  const { provenance, view, label, clockMs, evaluated, allDecisions, allCandles, allTrades } = params;
  const raw = evaluated.raw;
  const ticker = raw?.contract_ticker ?? 'NO_ACTIVE_CONTRACT';
  const openMs = parseUtcMs(raw?.open_time_utc);
  const closeMs = parseUtcMs(raw?.close_time_utc);
  const clockSec = Math.floor(clockMs / 1000);

  const windowDecisions = allDecisions.filter(
    (d) => d.contract_ticker === ticker && (parseUtcMs(d.timestamp) ?? Infinity) <= clockMs
  );

  // Include warm-up + active window candles up to active clock (no look-ahead)
  const warmupStartSec = openMs !== null ? Math.floor((openMs - 30 * 60 * 1000) / 1000) : 0;
  const windowCandles = allCandles.filter(
    (c) => c.time_sec >= warmupStartSec && c.time_sec + 60 <= clockSec
  );

  const windowTrades = allTrades.filter(
    (t) =>
      Date.parse(t.timestamp) <= clockMs &&
      (t.contract_ticker === ticker ||
        (t.venue_kind === 'btc_exchange' && openMs !== null && t.time_sec * 1000 >= openMs))
  );

  return {
    schema_version: 'btc15.window_export.v1',
    exported_at_utc: new Date().toISOString(),
    provenance: {
      mode: provenance,
      view,
      label,
      paper_only: true,
      credentials_included: false,
    },
    clock_utc: new Date(clockMs).toISOString(),
    contract_ticker: ticker,
    window_open_utc: raw?.open_time_utc ?? null,
    window_close_utc: raw?.close_time_utc ?? null,
    displayed_status: {
      recommendation: evaluated.displayedRecommendation,
      is_suppressed: evaluated.isSuppressed,
      suppression_reasons: evaluated.suppressionReasons,
      primary_reason: evaluated.primaryReason,
      eligibility: evaluated.eligibility,
    },
    raw_decision: raw,
    window_decisions: windowDecisions,
    window_candles: windowCandles,
    window_trades: windowTrades,
    window_books: visibleBooks(params.allBooks, raw, clockMs),
  };
}
