import { computeSourceAgeSeconds, computeTimeRemainingSeconds, parseUtcMs } from './clock';
import { isValidNumber } from './format';
import type {
  ContractDecisionEntry,
  DisplayedRecommendation,
  EvaluatedDecision,
  EvidenceEligibility,
  RawDecisionReport,
  RecordProvenance,
  SuppressionReason,
  TerminalSettings,
} from './types';

const CONNECTED_ELIGIBLE_SOURCES = new Set(['kalshi_api', 'cf_benchmarks']);

export function isValidDecimalQuote(v: unknown): v is number {
  return typeof v === 'number' && Number.isFinite(v) && v >= 0 && v <= 1;
}

/**
 * Computes same-side midpoint ONLY when both bid and ask are valid decimals in [0, 1]
 * and bid <= ask (non-crossed). Never substitutes a last trade.
 */
export function computeSameSideMidpoint(bid: number | null, ask: number | null): number | null {
  if (!isValidDecimalQuote(bid) || !isValidDecimalQuote(ask)) return null;
  if (bid > ask) return null; // Crossed quotes
  return Math.round(((bid + ask) / 2) * 10000) / 10000;
}

export function evaluateEligibility(
  report: RawDecisionReport | null,
  provenance: RecordProvenance
): EvidenceEligibility {
  const claim = report?.settlement_index_source ?? 'Unavailable';

  if (!report) {
    return {
      eligible: false,
      label: 'Not eligible',
      detail: 'No active decision report.',
      engineSourceClaim: 'Unavailable',
    };
  }

  if (provenance === 'demo') {
    return {
      eligible: false,
      label: 'Synthetic demo (unverified)',
      detail: 'Demo fixtures and simulated feeds are never eligible as real edge evidence.',
      engineSourceClaim: claim,
    };
  }

  if (provenance === 'imported') {
    const rawFlag = report.counts_as_edge_evidence ? 'true' : 'false';
    return {
      eligible: false,
      label: 'Local import (unverified)',
      detail: `File-drop imports are never promoted to verified status. Engine source claim: "${claim}" (counts_as_edge_evidence=${rawFlag}).`,
      engineSourceClaim: claim,
    };
  }

  // Connected mode: requires eligible source AND counts_as_edge_evidence === true
  const normalizedSource = claim.toLowerCase();
  const isEligibleSource = CONNECTED_ELIGIBLE_SOURCES.has(normalizedSource);
  if (isEligibleSource && report.counts_as_edge_evidence === true) {
    return {
      eligible: true,
      label: 'Eligible evidence',
      detail: `Connected source "${claim}" with counts_as_edge_evidence=true.`,
      engineSourceClaim: claim,
    };
  }

  return {
    eligible: false,
    label: 'Ineligible source',
    detail: `Connected mode requires source in [kalshi_api, cf_benchmarks] and counts_as_edge_evidence=true. Received "${claim}" (flag=${String(report.counts_as_edge_evidence)}).`,
    engineSourceClaim: claim,
  };
}

export function evaluateDecisionReport(params: {
  report: RawDecisionReport | null;
  clockMs: number;
  provenance: RecordProvenance;
  settings: TerminalSettings;
  expectedTicker?: string | null;
  disconnected?: boolean;
}): EvaluatedDecision {
  const { report, clockMs, provenance, settings, expectedTicker, disconnected } = params;
  const eligibility = evaluateEligibility(report, provenance);

  if (!report) {
    return {
      raw: null,
      displayedRecommendation: 'AWAITING NEXT MARKET',
      isSuppressed: true,
      suppressionReasons: [
        {
          code: 'NO_REPORT',
          message: 'Awaiting next market report from the monitor.',
        },
      ],
      primaryReason: 'Awaiting next market.',
      timeRemainingSeconds: 0,
      isExpired: true,
      signedDistanceToTarget: null,
      distanceDriverLabel: 'Settlement reference unavailable',
      yesMidpoint: null,
      noMidpoint: null,
      modelVsMidpointPp: null,
      spreadComputed: null,
      sourceAgeSeconds: null,
      isStale: true,
      eligibility,
      paperPlanAvailable: false,
      paperPlan: null,
    };
  }

  const suppressionReasons: SuppressionReason[] = [];

  // 1. Paper-only hard safety rule: reject any report enabling execution
  if (report.approved_for_execution === true) {
    suppressionReasons.push({
      code: 'EXECUTION_ENABLED_REJECTED',
      message:
        'Report rejected: approved_for_execution=true is prohibited in this paper-only terminal.',
    });
  }

  // 2. Disconnected connected-mode guardrail
  if (disconnected) {
    suppressionReasons.push({
      code: 'DISCONNECTED',
      message: 'Upstream bridge disconnected. Retaining last known values and suppressing directional call.',
    });
  }

  // 3. Countdown & expiry from close_time_utc and active clock
  const closeMs = parseUtcMs(report.close_time_utc);
  const openMs = parseUtcMs(report.open_time_utc);
  const timeRemainingSeconds = computeTimeRemainingSeconds(report.close_time_utc, clockMs);
  const isExpired = closeMs === null || clockMs >= closeMs || (openMs !== null && clockMs < openMs);

  if (closeMs === null || clockMs >= closeMs) {
    suppressionReasons.push({
      code: 'EXPIRED_WINDOW',
      message: 'Contract window has expired. Expired recommendations are never carried forward.',
    });
  }

  // 4. Ticker mismatch check
  if (expectedTicker && report.contract_ticker !== expectedTicker) {
    suppressionReasons.push({
      code: 'TICKER_MISMATCH',
      message: `Report ticker (${report.contract_ticker}) does not match active contract (${expectedTicker}).`,
    });
  }

  // 5. Source timestamp freshness check
  const sourceAgeSeconds = computeSourceAgeSeconds(report.timestamp, clockMs);
  const isStale = sourceAgeSeconds === null || sourceAgeSeconds > settings.decisionTimeoutSeconds;
  if (isStale) {
    suppressionReasons.push({
      code: 'STALE_DECISION',
      message:
        sourceAgeSeconds === null
          ? 'Decision timestamp missing or invalid.'
          : `Decision source timestamp is ${sourceAgeSeconds}s old (exceeds ${settings.decisionTimeoutSeconds}s limit).`,
    });
  }

  // 6. Target & settlement reference validation
  if (!isValidNumber(report.target_price) || report.target_price <= 0) {
    suppressionReasons.push({
      code: 'MISSING_TARGET',
      message: 'Target strike price is missing or invalid.',
    });
  }

  if (!isValidNumber(report.settlement_index) || report.settlement_index <= 0) {
    suppressionReasons.push({
      code: 'MISSING_SETTLEMENT_REF',
      message: 'Settlement reference index is unavailable. Cannot evaluate distance to target.',
    });
  }

  // 7. Quote integrity & crossed quote detection
  const yesQuotesPresent = isValidDecimalQuote(report.yes_bid) && isValidDecimalQuote(report.yes_ask);
  const noQuotesPresent = isValidDecimalQuote(report.no_bid) && isValidDecimalQuote(report.no_ask);
  const yesCrossed = yesQuotesPresent && (report.yes_bid as number) > (report.yes_ask as number);
  const noCrossed = noQuotesPresent && (report.no_bid as number) > (report.no_ask as number);

  if (!yesQuotesPresent || !noQuotesPresent) {
    suppressionReasons.push({
      code: 'MISSING_QUOTES',
      message: 'Essential YES/NO bid or ask quotes are missing or out of [0, 1] bounds.',
    });
  } else if (yesCrossed || noCrossed) {
    suppressionReasons.push({
      code: 'CROSSED_QUOTES',
      message: 'Crossed quotes detected (bid exceeds ask). Midpoint and directional display suppressed.',
    });
  }

  // 8. Contradictory probabilities check
  const probUpValid = isValidDecimalQuote(report.model_probability_up);
  const probDownValid = isValidDecimalQuote(report.model_probability_down);
  if (!probUpValid || !probDownValid) {
    suppressionReasons.push({
      code: 'INVALID_PROBABILITIES',
      message: 'Model UP/DOWN probabilities are missing or outside [0, 1].',
    });
  } else {
    const sum = (report.model_probability_up as number) + (report.model_probability_down as number);
    if (Math.abs(sum - 1) > 0.02) {
      suppressionReasons.push({
        code: 'INVALID_PROBABILITIES',
        message: `Contradictory probabilities: UP + DOWN = ${(sum * 100).toFixed(1)}% (expected 100%).`,
      });
    }
  }

  // Compute honest derived display metrics (never inventing values)
  const signedDistanceToTarget =
    isValidNumber(report.settlement_index) && isValidNumber(report.target_price)
      ? Math.round((report.settlement_index - report.target_price) * 100) / 100
      : null;

  const distanceDriverLabel = isValidNumber(report.settlement_index)
    ? `Driven by settlement reference (${report.settlement_index_source ?? 'unknown'})`
    : 'Settlement reference unavailable';

  const yesMidpoint = computeSameSideMidpoint(report.yes_bid, report.yes_ask);
  const noMidpoint = computeSameSideMidpoint(report.no_bid, report.no_ask);

  const modelVsMidpointPp =
    probUpValid && yesMidpoint !== null
      ? Math.round(((report.model_probability_up as number) - yesMidpoint) * 1000) / 10
      : null;

  const spreadComputed =
    isValidNumber(report.bid_ask_spread)
      ? report.bid_ask_spread
      : yesQuotesPresent && !yesCrossed
        ? Math.round(((report.yes_ask as number) - (report.yes_bid as number)) * 10000) / 10000
        : null;

  const rawRecNormalized: DisplayedRecommendation =
    report.recommendation === 'BUY YES'
      ? 'BUY YES'
      : report.recommendation === 'BUY NO'
        ? 'BUY NO'
        : 'NO TRADE';

  const hasSuppression = suppressionReasons.length > 0;
  const displayedRecommendation: DisplayedRecommendation = hasSuppression
    ? 'NO TRADE'
    : rawRecNormalized;

  const isSuppressed = hasSuppression && (rawRecNormalized !== 'NO TRADE' || suppressionReasons.some((r) => r.code !== 'NO_REPORT'));

  const primaryReason = hasSuppression
    ? suppressionReasons[0].message
    : report.reason || 'No trade criteria met.';

  const paperPlan = report.paper_plan ?? null;
  const paperPlanAvailable = Boolean(
    paperPlan &&
      (isValidNumber(paperPlan.entry_price) ||
        isValidNumber(paperPlan.cut_price) ||
        isValidNumber(paperPlan.take_profit_price))
  );

  return {
    raw: report,
    displayedRecommendation,
    isSuppressed,
    suppressionReasons,
    primaryReason,
    timeRemainingSeconds,
    isExpired,
    signedDistanceToTarget,
    distanceDriverLabel,
    yesMidpoint,
    noMidpoint,
    modelVsMidpointPp,
    spreadComputed,
    sourceAgeSeconds,
    isStale,
    eligibility,
    paperPlanAvailable,
    paperPlan,
  };
}

/**
 * Groups raw reports into one decision entry per contract ticker, with subsequent updates timestamped.
 * Never counts each tick as a new trade.
 */
export function buildContractDecisionHistory(params: {
  reports: RawDecisionReport[];
  clockMs: number;
  provenance: RecordProvenance;
  settings: TerminalSettings;
}): ContractDecisionEntry[] {
  const { reports, clockMs, provenance, settings } = params;
  const grouped = new Map<string, RawDecisionReport[]>();

  // Sort chronologically first
  const sorted = [...reports].sort((a, b) => Date.parse(a.timestamp) - Date.parse(b.timestamp));

  for (const r of sorted) {
    const key = r.contract_ticker;
    const list = grouped.get(key) ?? [];
    // Deduplicate exact same timestamp for same contract
    if (!list.some((existing) => existing.timestamp === r.timestamp)) {
      list.push(r);
      grouped.set(key, list);
    }
  }

  const entries: ContractDecisionEntry[] = [];

  for (const [ticker, list] of grouped.entries()) {
    const first = list[0];
    const latest = list[list.length - 1];
    const latestEvaluated = evaluateDecisionReport({
      report: latest,
      clockMs,
      provenance,
      settings,
    });

    const updates = list.map((item) => {
      const itemClockMs = parseUtcMs(item.timestamp) ?? clockMs;
      const ev = evaluateDecisionReport({
        report: item,
        clockMs: itemClockMs,
        provenance,
        settings,
      });
      return {
        timestamp: item.timestamp,
        rawRecommendation: item.recommendation,
        displayedRecommendation: ev.displayedRecommendation,
        yesNetEdge: item.yes_net_edge,
        noNetEdge: item.no_net_edge,
        reason: ev.primaryReason,
        isSuppressed: ev.isSuppressed,
      };
    });

    entries.push({
      contract_ticker: ticker,
      event_ticker: latest.event_ticker,
      open_time_utc: latest.open_time_utc,
      close_time_utc: latest.close_time_utc,
      firstTimestamp: first.timestamp,
      latestTimestamp: latest.timestamp,
      updateCount: list.length,
      initialRecommendation: first.recommendation,
      latestRaw: latest,
      latestEvaluated,
      updates,
    });
  }

  // Return newest market first
  return entries.sort((a, b) => Date.parse(b.open_time_utc) - Date.parse(a.open_time_utc));
}
