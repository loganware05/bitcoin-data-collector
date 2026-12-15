import { TimedDecision } from './TimedDecision';
import {
  AlertTriangle,
  ArrowDownRight,
  ArrowUpRight,
  Download,
  FileSearch,
  MinusCircle,
  RefreshCw,
  ShieldCheck,
  ShieldOff,
} from 'lucide-react';
import {
  UNAVAILABLE,
  formatAgeSeconds,
  formatEdgeCents,
  formatPercentagePoints,
  formatProbabilityPct,
  formatQuoteCents,
} from '../domain/format';
import type { DemoScenarioId, EvaluatedDecision, RecordProvenance } from '../domain/types';

interface DecisionRailProps {
  experimentClock?: number;
  evaluated: EvaluatedDecision;
  provenance: RecordProvenance;
  demoScenario: DemoScenarioId;
  onInspectEvidence: () => void;
  onExportWindow: () => void;
  onRestoreFeed?: () => void;
}

export function DecisionRail({
  experimentClock,
  evaluated,
  provenance,
  demoScenario,
  onInspectEvidence,
  onExportWindow,
  onRestoreFeed,
}: DecisionRailProps) {
  const raw = evaluated.raw;
  const rec = evaluated.displayedRecommendation;

  const bannerConfig =
    rec === 'BUY YES'
      ? {
          bg: 'bg-[#14B8A6]/12 border-[#14B8A6]/45',
          text: 'text-[#2DD4BF]',
          Icon: ArrowUpRight,
          subtitle: provenance === 'demo' ? 'Synthetic paper call (illustrative)' : 'Paper recommendation',
        }
      : rec === 'BUY NO'
        ? {
            bg: 'bg-[#F06464]/12 border-[#F06464]/45',
            text: 'text-[#FCA5A5]',
            Icon: ArrowDownRight,
            subtitle: provenance === 'demo' ? 'Synthetic paper call (illustrative)' : 'Paper recommendation',
          }
        : rec === 'AWAITING NEXT MARKET'
          ? {
              bg: 'bg-[#16202C] border-[#2C3E52]',
              text: 'text-[#CBD5E1]',
              Icon: MinusCircle,
              subtitle: 'No active report for current window',
            }
          : evaluated.isSuppressed
            ? {
                bg: 'bg-[#F59E0B]/12 border-[#F59E0B]/45',
                text: 'text-[#FBBF24]',
                Icon: AlertTriangle,
                subtitle: `Suppressed (raw engine: ${raw?.recommendation ?? 'N/A'})`,
              }
            : {
                bg: 'bg-[#16202C] border-[#2C3E52]',
                text: 'text-[#E8EEF5]',
                Icon: MinusCircle,
                subtitle: 'Abstain · See engine reason',
              };

  const BannerIcon = bannerConfig.Icon;
  const modelUpPct = raw?.model_probability_up !== null && raw?.model_probability_up !== undefined
    ? Math.max(0, Math.min(100, raw.model_probability_up * 100))
    : null;
  const yesMidPct =
    evaluated.yesMidpoint !== null
      ? Math.max(0, Math.min(100, evaluated.yesMidpoint * 100))
      : null;

  const canRestoreDemoFault =
    provenance === 'demo' &&
    (demoScenario === 'stale_feed' || demoScenario === 'missing_reference') &&
    onRestoreFeed;

  const banner = (
    <div
      data-testid="decision-banner"
      className={`border rounded px-3 py-2.5 ${bannerConfig.bg}`}
    >
      <div className="flex items-start justify-between gap-2">
        <div>
          <div className="text-[11px] font-medium text-[#98A9BC]">Paper decision</div>
          <div
            data-testid="displayed-recommendation"
            className={`flex items-center gap-1.5 text-xl font-bold tracking-tight font-mono-tabular mt-0.5 ${bannerConfig.text}`}
          >
            <BannerIcon className="w-5 h-5 shrink-0" aria-hidden="true" />
            <span>{rec}</span>
          </div>
          <div className="text-[11px] text-[#98A9BC] mt-0.5">{bannerConfig.subtitle}</div>
        </div>

        {canRestoreDemoFault && (
          <button
            type="button"
            onClick={onRestoreFeed}
            className="inline-flex items-center gap-1 px-2 py-1 text-[11px] font-medium bg-[#1D2B3B] hover:bg-[#27394F] text-[#E8EEF5] border border-[#334861] rounded-sm transition-colors whitespace-nowrap cursor-pointer"
          >
            <RefreshCw className="w-3 h-3" aria-hidden="true" />
            Restore feed
          </button>
        )}
      </div>

      <p
        data-testid="decision-reason"
        className="text-[12.5px] leading-snug text-[#E8EEF5] mt-2 pt-2 border-t border-[#1F2D3D]/80"
      >
        {evaluated.primaryReason}
      </p>
    </div>
  );

  return (
    <aside
      aria-label="Paper decision engine readout"
      className="h-full bg-[#111923] border border-[#1F2D3D] rounded flex flex-col justify-between p-3.5 gap-3"
    >
      <div className="space-y-3">
        {experimentClock === undefined ? banner : (
          <TimedDecision now={experimentClock} ticker={raw?.contract_ticker ?? ''}
            close={Date.parse(raw?.close_time_utc ?? '')}>
            {banner}
          </TimedDecision>
        )}

        {/* Shared Scale: Model UP vs YES Midpoint */}
        <div className="space-y-1.5">
          <div className="flex items-baseline justify-between gap-2 text-xs">
            <span className="text-[#98A9BC] font-medium">Model UP vs YES midpoint</span>
            <span
              data-testid="model-vs-midpoint"
              className="font-mono-tabular font-semibold text-[#E8EEF5]"
            >
              {formatPercentagePoints(evaluated.modelVsMidpointPp)} vs mid
            </span>
          </div>

          <div className="grid grid-cols-2 gap-2 text-xs font-mono-tabular">
            <div className="flex items-center justify-between bg-[#0B1016] border border-[#182330] rounded-sm px-2 py-1">
              <span className="text-[#14B8A6]">Model UP</span>
              <span data-testid="model-up-value" className="font-semibold text-[#E8EEF5]">
                {formatProbabilityPct(raw?.model_probability_up)}
              </span>
            </div>
            <div className="flex items-center justify-between bg-[#0B1016] border border-[#182330] rounded-sm px-2 py-1">
              <span className="text-[#60A5FA]">YES Mid</span>
              <span data-testid="yes-midpoint-value" className="font-semibold text-[#E8EEF5]">
                {formatProbabilityPct(evaluated.yesMidpoint)}
              </span>
            </div>
          </div>

          {/* 0..100% Shared Horizontal Scale */}
          <div className="relative pt-1 pb-2" aria-hidden="true">
            <div className="h-2 bg-[#0B1016] border border-[#1F2D3D] rounded-sm relative overflow-hidden">
              <div className="absolute left-1/2 top-0 bottom-0 w-px bg-[#2C3E52]" />
              {modelUpPct !== null && yesMidPct !== null && (
                <div
                  className="absolute top-0 bottom-0 bg-[#3B82F6]/30"
                  style={{
                    left: `${Math.min(modelUpPct, yesMidPct)}%`,
                    width: `${Math.abs(modelUpPct - yesMidPct)}%`,
                  }}
                />
              )}
              {yesMidPct !== null && (
                <div
                  className="absolute top-0 bottom-0 w-[3px] bg-[#3B82F6]"
                  style={{ left: `calc(${yesMidPct}% - 1.5px)` }}
                />
              )}
              {modelUpPct !== null && (
                <div
                  className="absolute top-0 bottom-0 w-[3px] bg-[#14B8A6]"
                  style={{ left: `calc(${modelUpPct}% - 1.5px)` }}
                />
              )}
            </div>
            <div className="flex justify-between text-[10px] font-mono-tabular text-[#6C7F94] mt-1">
              <span>0%</span>
              <span>50%</span>
              <span>100%</span>
            </div>
          </div>

          <p className="text-[11px] leading-snug text-[#98A9BC]">
            Model-to-midpoint difference is not realizable profit. Entering YES pays the ask plus
            modeled fee input ({formatQuoteCents(raw?.fee_per_contract)}).
          </p>
        </div>

        {/* Tradable Quotes & Engine Net Edge Table */}
        <div className="border border-[#182330] rounded-sm overflow-hidden">
          <table className="w-full text-xs font-mono-tabular border-collapse">
            <thead>
              <tr className="bg-[#0B1016] text-[#6C7F94] border-b border-[#182330] text-[11px]">
                <th className="text-left font-medium px-2 py-1.5">Side</th>
                <th className="text-right font-medium px-2 py-1.5">Bid</th>
                <th className="text-right font-medium px-2 py-1.5">Ask</th>
                <th className="text-right font-medium px-2 py-1.5">Net edge</th>
              </tr>
            </thead>
            <tbody className="divide-y divide-[#182330]">
              <tr>
                <td className="px-2 py-1.5 font-semibold text-[#14B8A6]">YES</td>
                <td className="px-2 py-1.5 text-right text-[#E8EEF5]">
                  {formatQuoteCents(raw?.yes_bid)}
                </td>
                <td className="px-2 py-1.5 text-right text-[#E8EEF5]">
                  {formatQuoteCents(raw?.yes_ask)}
                </td>
                <td
                  data-testid="yes-net-edge"
                  className={`px-2 py-1.5 text-right font-semibold ${
                    raw?.yes_net_edge !== null && raw?.yes_net_edge !== undefined && raw.yes_net_edge > 0
                      ? 'text-[#14B8A6]'
                      : raw?.yes_net_edge !== null && raw?.yes_net_edge !== undefined && raw.yes_net_edge < 0
                        ? 'text-[#F06464]'
                        : 'text-[#E8EEF5]'
                  }`}
                >
                  {formatEdgeCents(raw?.yes_net_edge, { signedPositive: true })}
                </td>
              </tr>
              <tr>
                <td className="px-2 py-1.5 font-semibold text-[#F06464]">NO</td>
                <td className="px-2 py-1.5 text-right text-[#E8EEF5]">
                  {formatQuoteCents(raw?.no_bid)}
                </td>
                <td className="px-2 py-1.5 text-right text-[#E8EEF5]">
                  {formatQuoteCents(raw?.no_ask)}
                </td>
                <td
                  data-testid="no-net-edge"
                  className={`px-2 py-1.5 text-right font-semibold ${
                    raw?.no_net_edge !== null && raw?.no_net_edge !== undefined && raw.no_net_edge > 0
                      ? 'text-[#14B8A6]'
                      : raw?.no_net_edge !== null && raw?.no_net_edge !== undefined && raw.no_net_edge < 0
                        ? 'text-[#F06464]'
                        : 'text-[#E8EEF5]'
                  }`}
                >
                  {formatEdgeCents(raw?.no_net_edge, { signedPositive: true })}
                </td>
              </tr>
            </tbody>
          </table>
        </div>

        {/* Compact Diagnostics Grid: Spread, Modeled Fee, Confidence, Age, Evidence Status */}
        <div className="grid grid-cols-2 gap-x-3 gap-y-1.5 text-[11.5px] pt-0.5">
          <div className="flex items-center justify-between">
            <span className="text-[#6C7F94]">Spread</span>
            <span className="font-mono-tabular text-[#E8EEF5]">
              {formatQuoteCents(evaluated.spreadComputed)}
            </span>
          </div>
          <div className="flex items-center justify-between">
            <span className="text-[#6C7F94]">Modeled fee</span>
            <span className="font-mono-tabular text-[#E8EEF5]">
              {formatQuoteCents(raw?.fee_per_contract)}
            </span>
          </div>
          <div className="flex items-center justify-between">
            <span className="text-[#6C7F94]">Confidence</span>
            <span className="font-mono-tabular text-[#E8EEF5]">
              {formatProbabilityPct(raw?.forecast_confidence)}
            </span>
          </div>
          <div className="flex items-center justify-between">
            <span className="text-[#6C7F94]">Source age</span>
            <span
              className={`font-mono-tabular ${
                evaluated.isStale ? 'text-[#F59E0B] font-semibold' : 'text-[#E8EEF5]'
              }`}
            >
              {formatAgeSeconds(evaluated.sourceAgeSeconds)}
            </span>
          </div>
        </div>

        {/* Evidence Eligibility & Paper Plan */}
        <div className="border-t border-[#182330] pt-2 space-y-1.5 text-[11.5px]">
          <div className="flex items-center justify-between gap-2">
            <span className="text-[#6C7F94]">Evidence grade</span>
            <span
              className={`inline-flex items-center gap-1 font-medium ${
                evaluated.eligibility.eligible ? 'text-[#14B8A6]' : 'text-[#98A9BC]'
              }`}
            >
              {evaluated.eligibility.eligible ? (
                <ShieldCheck className="w-3.5 h-3.5 shrink-0" aria-hidden="true" />
              ) : (
                <ShieldOff className="w-3.5 h-3.5 shrink-0" aria-hidden="true" />
              )}
              <span className="truncate">{evaluated.eligibility.label}</span>
            </span>
          </div>

          <div className="flex items-center justify-between gap-2">
            <span className="text-[#6C7F94]">Paper plan</span>
            {evaluated.paperPlanAvailable && evaluated.paperPlan ? (
              <span className="font-mono-tabular text-[#E8EEF5]">
                In {formatQuoteCents(evaluated.paperPlan.entry_price)} · Cut{' '}
                {formatQuoteCents(evaluated.paperPlan.cut_price)} · TP{' '}
                {formatQuoteCents(evaluated.paperPlan.take_profit_price)}
              </span>
            ) : (
              <span className="text-[#6C7F94]">Exit model unavailable.</span>
            )}
          </div>
          {evaluated.paperPlanAvailable && evaluated.paperPlan && (
            <div className="text-[10.5px] text-[#6C7F94]">
              Basis: {evaluated.paperPlan.liquidation_basis === 'early_exit' ? 'Early liquidation (separate from settlement)' : 'Settlement'}
            </div>
          )}
        </div>
      </div>

      {/* Primary Actions */}
      <div className="flex items-center gap-2 pt-2 border-t border-[#182330]">
        <button
          type="button"
          onClick={onInspectEvidence}
          className="flex-1 inline-flex items-center justify-center gap-1.5 px-3 py-2 text-xs font-semibold bg-[#1D2B3B] hover:bg-[#26384D] text-[#E8EEF5] border border-[#334861] rounded-sm transition-colors whitespace-nowrap cursor-pointer"
        >
          <FileSearch className="w-3.5 h-3.5 shrink-0" aria-hidden="true" />
          Inspect evidence
        </button>
        <button
          type="button"
          onClick={onExportWindow}
          aria-label="Export selected window as JSON"
          className="inline-flex items-center justify-center gap-1.5 px-3 py-2 text-xs font-medium bg-[#0B1016] hover:bg-[#16202C] text-[#98A9BC] hover:text-[#E8EEF5] border border-[#1F2D3D] rounded-sm transition-colors whitespace-nowrap cursor-pointer"
        >
          <Download className="w-3.5 h-3.5 shrink-0" aria-hidden="true" />
          Export
        </button>
      </div>
    </aside>
  );
}
