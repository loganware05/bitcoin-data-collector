import { parseUtcMs } from './clock';
import type { RawDecisionReport, RecordProvenance, WindowOutcomeRecord } from './types';

export interface HistoricalBenchmarkStrategy {
  name: string;
  targetHits: number;
  closedPositions: number;
  simulatedClosedPnlUsd: number;
  objectiveNote: string;
}

export interface HistoricalBenchmarkPacket {
  title: string;
  dateUtc: string;
  sourceReference: string;
  scheduledWindows: number;
  usableWindows: number;
  missingWindows: number;
  coveragePct: number;
  strategies: HistoricalBenchmarkStrategy[];
  caveats: string[];
}

/**
 * Isolated, dated historical benchmark from the repository's December 9, 2026 forward packet.
 * Strictly separated from active Demo, Imported, or Connected sessions.
 * Never fabricates an underlying equity curve.
 */
export const DEC_9_2026_FORWARD_BENCHMARK: HistoricalBenchmarkPacket = {
  title: 'Historical Benchmark — Dec 9, 2026 Forward Packet',
  dateUtc: '2026-12-09',
  sourceReference: 'loganware05/bitcoin-data-collector (.agent/evidence/kxbtc15m-forward/CAPTAIN_PACKET.md)',
  scheduledWindows: 672,
  usableWindows: 604,
  missingWindows: 68,
  coveragePct: Math.round((604 / 672) * 1000) / 10,
  strategies: [
    {
      name: 'Five-contract distance rule',
      targetHits: 179,
      closedPositions: 456,
      simulatedClosedPnlUsd: -138.17,
      objectiveNote: 'Missed $1 net early-exit objective (target-hit count is not a win rate).',
    },
    {
      name: 'Distance + velocity rule',
      targetHits: 159,
      closedPositions: 350,
      simulatedClosedPnlUsd: -52.23,
      objectiveNote: 'Missed $1 net early-exit objective (target-hit count is not a win rate).',
    },
  ],
  caveats: [
    'Historical hypothetical aggregates only; no underlying equity curve is invented or interpolated.',
    'The $1 target-hit count is strictly NOT a win rate and cannot be read as profitability.',
    'Quote size at fill and exchange-origin timestamp age were unverified in this forward packet.',
    'This historical evidence does NOT establish profitability.',
  ],
};

export interface SessionPerformanceSummary {
  provenance: RecordProvenance;
  timePeriodLabel: string;
  totalContractsSeen: number;
  prespecifiedForecasts: number;
  directionalCalls: number;
  noTradeCount: number;
  closedPaperPositions: number;
  unresolvedExits: number;
  missingMarkets: number;
  finalizedCalibrationCount: number;
  calibrationAccuracyPct: number | null;
  afterCostPnlUsd: number | null;
  maxDrawdownUsd: number | null;
  exclusionsNote: string;
}

/**
 * Summarizes performance for a single provenance bucket (Demo, Imported, or Connected),
 * counting independent contracts (one prespecified forecast per contract) and finalized outcomes
 * strictly without look-ahead (only outcomes whose close_time_utc <= clockMs).
 */
export function computeSessionPerformance(params: {
  provenance: RecordProvenance;
  decisions: RawDecisionReport[];
  outcomes: WindowOutcomeRecord[];
  clockMs: number;
}): SessionPerformanceSummary {
  const { provenance, decisions, outcomes, clockMs } = params;

  // Group by unique contract ticker — take first valid non-execution report per contract as prespecified forecast
  const byContract = new Map<string, RawDecisionReport>();
  const sorted = [...decisions]
    .filter((d) => !d.approved_for_execution)
    .sort((a, b) => Date.parse(a.timestamp) - Date.parse(b.timestamp));

  for (const d of sorted) {
    if (!byContract.has(d.contract_ticker)) {
      byContract.set(d.contract_ticker, d);
    }
  }

  const outcomeMap = new Map<string, WindowOutcomeRecord>();
  for (const o of outcomes) {
    const closeMs = parseUtcMs(o.close_time_utc);
    // Strict anti-look-ahead: never reveal outcome before contract close time
    if (closeMs !== null && closeMs <= clockMs) {
      outcomeMap.set(o.contract_ticker, o);
    }
  }

  const contracts = Array.from(byContract.values());
  let directionalCalls = 0;
  let noTradeCount = 0;
  let closedPaperPositions = 0;
  let unresolvedExits = 0;
  let missingMarkets = 0;
  let finalizedCalibrationCount = 0;
  let calibrationCorrect = 0;
  const closedPnls: number[] = [];

  for (const rep of contracts) {
    if (rep.recommendation === 'BUY YES' || rep.recommendation === 'BUY NO') {
      directionalCalls++;
    } else {
      noTradeCount++;
    }

    const out = outcomeMap.get(rep.contract_ticker);
    if (!out) {
      if (rep.recommendation === 'BUY YES' || rep.recommendation === 'BUY NO') {
        unresolvedExits++;
      }
      continue;
    }

    if (out.exit_status === 'missing_market' || out.outcome === 'MISSING') {
      missingMarkets++;
      continue;
    }

    if (out.outcome === 'YES' || out.outcome === 'NO') {
      if (rep.model_probability_up !== null && rep.model_probability_up !== 0.5) {
        finalizedCalibrationCount++;
        const predictedYes = rep.model_probability_up > 0.5;
        if ((predictedYes && out.outcome === 'YES') || (!predictedYes && out.outcome === 'NO')) {
          calibrationCorrect++;
        }
      }
    }

    if (out.exit_status === 'closed' && typeof out.paper_closed_pnl === 'number' && Number.isFinite(out.paper_closed_pnl)) {
      closedPaperPositions++;
      closedPnls.push(out.paper_closed_pnl);
    } else if (out.exit_status === 'unresolved') {
      unresolvedExits++;
    }
  }

  // Also count missing markets present in outcomes but absent from decisions
  for (const o of outcomeMap.values()) {
    if (!byContract.has(o.contract_ticker) && (o.outcome === 'MISSING' || o.exit_status === 'missing_market')) {
      missingMarkets++;
    }
  }

  let afterCostPnlUsd: number | null = null;
  let maxDrawdownUsd: number | null = null;
  if (closedPnls.length > 0) {
    let cum = 0;
    let peak = 0;
    let maxDd = 0;
    for (const p of closedPnls) {
      cum += p;
      if (cum > peak) peak = cum;
      const dd = peak - cum;
      if (dd > maxDd) maxDd = dd;
    }
    afterCostPnlUsd = Math.round(cum * 100) / 100;
    maxDrawdownUsd = Math.round(maxDd * 100) / 100;
  }

  const timestamps = sorted.map((d) => Date.parse(d.open_time_utc)).filter(Number.isFinite);
  const closeTimes = sorted.map((d) => Date.parse(d.close_time_utc)).filter(Number.isFinite);
  const timePeriodLabel =
    timestamps.length > 0 && closeTimes.length > 0
      ? `${new Date(Math.min(...timestamps)).toISOString().slice(0, 16).replace('T', ' ')} – ${new Date(Math.max(...closeTimes)).toISOString().slice(11, 16)} UTC`
      : 'No contracts recorded';

  const calibrationAccuracyPct =
    finalizedCalibrationCount > 0
      ? Math.round((calibrationCorrect / finalizedCalibrationCount) * 1000) / 10
      : null;

  return {
    provenance,
    timePeriodLabel,
    totalContractsSeen: contracts.length + missingMarkets,
    prespecifiedForecasts: contracts.length,
    directionalCalls,
    noTradeCount,
    closedPaperPositions,
    unresolvedExits,
    missingMarkets,
    finalizedCalibrationCount,
    calibrationAccuracyPct,
    afterCostPnlUsd,
    maxDrawdownUsd,
    exclusionsNote:
      'One prespecified forecast counted per independent 15m contract. Open/unfinalized windows and execution-flagged reports are excluded from finalized calibration.',
  };
}
