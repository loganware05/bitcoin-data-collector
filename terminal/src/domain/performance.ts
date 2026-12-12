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

export interface PaperClose {
  ticker: string;
  closeMs: number;
  pnl: number;
  cumulative: number;
  drawdown: number;
}

export interface SessionPerformanceSummary {
  closes: PaperClose[];
  wins: number;
  losses: number;
  flat: number;
  meanPnl: number | null;
  winRate: number | null;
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
    .filter(d => !d.approved_for_execution && Date.parse(d.timestamp) <= clockMs &&
      Date.parse(d.timestamp) >= Date.parse(d.open_time_utc) && Date.parse(d.timestamp) < Date.parse(d.close_time_utc))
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
    const rep = byContract.get(o.contract_ticker);
    if (closeMs !== null && closeMs <= clockMs && (!rep || closeMs === Date.parse(rep.close_time_utc))) {
      outcomeMap.set(o.contract_ticker, o);
    }
  }

  const contracts = [...byContract.values()].sort((a, b) =>
    Date.parse(a.close_time_utc) - Date.parse(b.close_time_utc) || a.contract_ticker.localeCompare(b.contract_ticker));
  let directionalCalls = 0;
  let noTradeCount = 0;
  let unresolvedExits = 0;
  let missingMarkets = 0;
  let finalizedCalibrationCount = 0;
  let calibrationCorrect = 0;
  const closes: PaperClose[] = [];
  let cumulative = 0, peak = 0, drawdown = 0;
  let wins = 0, losses = 0;
  const cents = (value: number) => Math.round(value * 100) / 100;

  for (const rep of contracts) {
    if (rep.recommendation === 'BUY YES' || rep.recommendation === 'BUY NO') {
      directionalCalls++;
    } else {
      noTradeCount++;
    }

    const out = outcomeMap.get(rep.contract_ticker);
    if (!out) continue;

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

    if (out.exit_status === 'closed' && (out.outcome === 'YES' || out.outcome === 'NO') &&
        typeof out.paper_closed_pnl === 'number' && Number.isFinite(out.paper_closed_pnl)) {
      const pnl = out.paper_closed_pnl;
      cumulative += pnl;
      peak = Math.max(peak, cumulative);
      drawdown = Math.max(drawdown, peak - cumulative);
      if (pnl > 0) wins++;
      if (pnl < 0) losses++;
      closes.push({ ticker: rep.contract_ticker, closeMs: Date.parse(out.close_time_utc), pnl,
        cumulative: cents(cumulative), drawdown: cents(peak - cumulative) });
    } else if (out.exit_status === 'unresolved') {
      unresolvedExits++;
    }
  }

  let missingWithoutReport = 0;
  // Also count missing markets present in outcomes but absent from decisions
  for (const o of outcomeMap.values()) {
    if (!byContract.has(o.contract_ticker) && (o.outcome === 'MISSING' || o.exit_status === 'missing_market')) {
      missingMarkets++;
      missingWithoutReport++;
    }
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
    totalContractsSeen: contracts.length + missingWithoutReport,
    prespecifiedForecasts: contracts.length,
    directionalCalls,
    noTradeCount,
    closedPaperPositions: closes.length,
    unresolvedExits,
    missingMarkets,
    finalizedCalibrationCount,
    calibrationAccuracyPct,
    afterCostPnlUsd: closes.length ? cents(cumulative) : null,
    maxDrawdownUsd: closes.length ? cents(drawdown) : null,
    closes, wins, losses, flat: closes.length - wins - losses,
    meanPnl: closes.length ? cents(cumulative / closes.length) : null,
    winRate: closes.length ? Math.round(wins * 1000 / closes.length) / 10 : null,
    exclusionsNote:
      'First forecast per contract. Only supplied outcomes count toward paper results. Directional calls alone do not establish positions.',
  };
}
