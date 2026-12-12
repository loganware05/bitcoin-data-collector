import { Clock, Crosshair, Radio } from 'lucide-react';
import {
  UNAVAILABLE,
  formatCountdownMmSs,
  formatSignedUsdDelta,
  formatUsd,
  formatUtcInterval,
} from '../domain/format';
import type { EvaluatedDecision } from '../domain/types';

interface MarketSummaryBarProps {
  evaluated: EvaluatedDecision;
  spotPrice: number | null;
  spotSource: string;
}

export function MarketSummaryBar({
  evaluated,
  spotPrice,
  spotSource,
}: MarketSummaryBarProps) {
  const raw = evaluated.raw;
  const countdownText = formatCountdownMmSs(evaluated.timeRemainingSeconds);
  const isUrgent = evaluated.timeRemainingSeconds > 0 && evaluated.timeRemainingSeconds <= 60;
  const dist = evaluated.signedDistanceToTarget;

  const distColor =
    dist === null
      ? 'text-[#98A9BC]'
      : dist > 0
        ? 'text-[#14B8A6]'
        : dist < 0
          ? 'text-[#F06464]'
          : 'text-[#E8EEF5]';

  return (
    <section
      aria-label="Active contract summary"
      className="bg-[#111923] border-b border-[#1F2D3D] px-3 sm:px-4 py-2"
    >
      {/* Mobile-first order: Countdown & contract status appear FIRST at phone width, inline strip on desktop */}
      <div className="flex flex-col lg:flex-row lg:items-center lg:justify-between gap-2.5 lg:gap-4">
        {/* Countdown + Contract Identity (Right on desktop, First on mobile) */}
        <div className="flex items-center justify-between lg:justify-end gap-4 order-1 lg:order-2 border-b lg:border-b-0 border-[#182330] pb-2 lg:pb-0 shrink-0">
          <div className="min-w-0">
            <div className="flex flex-col items-start sm:flex-row sm:items-center sm:gap-2 text-xs text-[#98A9BC]">
              <span className="font-mono-tabular font-semibold text-[#E8EEF5] break-all">
                {raw?.contract_ticker ?? 'Awaiting contract'}
              </span>
              <span className="hidden sm:inline" aria-hidden="true">·</span>
              <span className="font-mono-tabular whitespace-nowrap">
                {formatUtcInterval(raw?.open_time_utc, raw?.close_time_utc)}
              </span>
            </div>
            <div className="text-[11px] text-[#6C7F94] truncate">
              {raw?.title ?? 'No active 15-minute window report'}
            </div>
          </div>

          <div
            className="flex items-center gap-2 pl-3 border-l border-[#1F2D3D] shrink-0"
            data-testid="countdown-block"
          >
            <Clock
              className={`w-4 h-4 shrink-0 ${
                evaluated.isExpired
                  ? 'text-[#F06464]'
                  : isUrgent
                    ? 'text-[#F59E0B]'
                    : 'text-[#98A9BC]'
              }`}
              aria-hidden="true"
            />
            <div className="text-right">
              <div
                data-testid="countdown-value"
                className={`font-mono-tabular text-[22px] leading-none font-bold tracking-tight ${
                  evaluated.isExpired
                    ? 'text-[#F06464]'
                    : isUrgent
                      ? 'text-[#F59E0B]'
                      : 'text-[#E8EEF5]'
                }`}
              >
                {countdownText}
              </div>
              <div className="text-[10px] text-[#6C7F94] whitespace-nowrap mt-0.5">
                {evaluated.isExpired ? 'Window closed' : 'Time remaining'}
              </div>
            </div>
          </div>
        </div>

        {/* Core Price Metrics: Target, Settlement Reference, Distance, Spot */}
        <div className="grid grid-cols-2 sm:grid-cols-4 gap-x-4 gap-y-2 order-2 lg:order-1 flex-1">
          {/* Target Price */}
          <div className="min-w-0">
            <div className="flex items-center gap-1 text-[11px] text-[#98A9BC]">
              <Crosshair className="w-3 h-3 text-[#F59E0B] shrink-0" aria-hidden="true" />
              <span>Target strike</span>
            </div>
            <div
              data-testid="target-price"
              className="font-mono-tabular text-[15px] font-semibold text-[#F59E0B] leading-snug"
            >
              {formatUsd(raw?.target_price)}
            </div>
            <div className="text-[11px] text-[#6C7F94] truncate">KXBTC15M boundary</div>
          </div>

          {/* Settlement Reference */}
          <div className="min-w-0">
            <div className="flex items-center gap-1 text-[11px] text-[#98A9BC]">
              <Radio className="w-3 h-3 text-[#3B82F6] shrink-0" aria-hidden="true" />
              <span>Settlement ref</span>
            </div>
            <div
              data-testid="settlement-reference"
              className="font-mono-tabular text-[15px] font-semibold text-[#60A5FA] leading-snug"
            >
              {formatUsd(raw?.settlement_index)}
            </div>
            <div className="text-[11px] text-[#6C7F94] truncate">
              Source: {raw?.settlement_index_source ?? UNAVAILABLE}
            </div>
          </div>

          {/* Signed Distance to Target */}
          <div className="min-w-0">
            <div className="text-[11px] text-[#98A9BC]">Distance to target</div>
            <div
              data-testid="distance-to-target"
              className={`font-mono-tabular text-[15px] font-semibold leading-snug ${distColor}`}
            >
              {formatSignedUsdDelta(dist)}
            </div>
            <div className="text-[11px] text-[#6C7F94] truncate" title={evaluated.distanceDriverLabel}>
              Driven by settlement ref
            </div>
          </div>

          {/* BTC/USD Spot (distinct from settlement reference) */}
          <div className="min-w-0">
            <div className="text-[11px] text-[#98A9BC]">BTC/USD spot</div>
            <div
              data-testid="spot-price"
              className="font-mono-tabular text-[15px] font-semibold text-[#E8EEF5] leading-snug"
            >
              {formatUsd(spotPrice)}
            </div>
            <div className="text-[11px] text-[#6C7F94] truncate">
              {spotPrice === null ? 'Separate spot feed' : spotSource || UNAVAILABLE}
            </div>
          </div>
        </div>
      </div>
    </section>
  );
}
