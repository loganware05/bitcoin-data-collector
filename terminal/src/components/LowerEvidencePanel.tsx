import { ForwardExperiment } from './ForwardExperiment';
import { PaperPositions } from './PaperPositions';
import type { PaperSnapshot } from '../domain/paper';
import { PaperHistory } from './PaperHistory';
import { useEffect, useMemo, useRef, useState } from 'react';
import {
  AlertTriangle,
  CheckCircle2,
  ChevronDown,
  ChevronRight,
  Clock,
  Info,
  WifiOff,
} from 'lucide-react';
import {
  UNAVAILABLE,
  formatAgeSeconds,
  formatEdgeCents,
  formatProbabilityPct,
  formatQuoteCents,
  formatSignedPnlUsd,
  formatUsd,
  formatUtcTime,
} from '../domain/format';
import {
  DEC_9_2026_FORWARD_BENCHMARK,
  type SessionPerformanceSummary,
} from '../domain/performance';
import { filterBtcExchangeTrades, filterLargeKalshiTrades } from '../domain/trades';
import type {
  ContractDecisionEntry,
  FeedHealthEntry,
  RecordProvenance,
  TerminalSettings,
  TradeRecord,
} from '../domain/types';

type LowerTab = 'trades' | 'decisions' | 'performance' | 'health';

interface LowerEvidencePanelProps {
  trades: TradeRecord[];
  activeTicker: string | null;
  decisionHistory: ContractDecisionEntry[];
  performance: SessionPerformanceSummary;
  paper: PaperSnapshot | null;
  paperStatus?: string;
  experimentEnabled: boolean;
  clockMs: number;
  feeds: FeedHealthEntry[];
  provenance: RecordProvenance;
  settings: TerminalSettings;
  onUpdateTradeFilters: (minContracts: number, minPremiumUsd: number) => void;
  onLocateTimestamp: (isoOrSec: string | number, label: string) => void;
}

export function LowerEvidencePanel({
  trades,
  activeTicker,
  decisionHistory,
  performance,
  paper,
  paperStatus,
  experimentEnabled,
  clockMs,
  feeds,
  provenance,
  settings,
  onUpdateTradeFilters,
  onLocateTimestamp,
}: LowerEvidencePanelProps) {
  const noTape = feeds.some(feed => feed.feed === 'trades' && feed.status === 'unavailable');
  const [activeTab, setActiveTab] = useState<LowerTab>(noTape ? 'decisions' : 'trades');
  const [showExperiment, setShowExperiment] = useState(false);
  const experimentButton = useRef<HTMLButtonElement>(null);
  const [jumpRequested, setJumpRequested] = useState(false);
  function jumpToResults() {
    experimentButton.current?.focus({ preventScroll: true });
    experimentButton.current?.scrollIntoView({ block: 'start' });
    setJumpRequested(false);
  }
  useEffect(() => {
    if (!experimentEnabled) return;
    function openExperiment() {
      if (window.location.hash !== '#forward-experiment') return;
      setActiveTab('performance');
      setShowExperiment(true);
      window.history.replaceState(null, '', location.pathname + location.search);
      setJumpRequested(true);
    }
    openExperiment();
    window.addEventListener('hashchange', openExperiment);
    return () => window.removeEventListener('hashchange', openExperiment);
  }, [experimentEnabled]);
  const [tradeVenueView, setTradeVenueView] = useState<'kalshi' | 'btc_exchange'>('kalshi');
  const [expandedTicker, setExpandedTicker] = useState<string | null>(null);

  const kalshiLargeTrades = useMemo(
    () =>
      filterLargeKalshiTrades({
        trades,
        activeTicker,
        minContracts: settings.minTradeContracts,
        minPremiumUsd: settings.minTradePremiumUsd,
      }),
    [trades, activeTicker, settings.minTradeContracts, settings.minTradePremiumUsd]
  );

  const btcSpotTrades = useMemo(() => filterBtcExchangeTrades(trades), [trades]);

  const tabs: Array<{ id: LowerTab; label: string; count?: number }> = [
    { id: 'trades', label: 'Large trades', count: kalshiLargeTrades.length },
    { id: 'decisions', label: 'Decisions', count: decisionHistory.length },
    { id: 'performance', label: 'Paper results' },
    { id: 'health', label: 'Feed health' },
  ];

  return (
    <section
      aria-label="Evidence, trades, paper results, and feed health"
      className="bg-[#111923] border border-[#1F2D3D] rounded overflow-hidden"
    >
      {/* Tab Strip */}
      <div
        role="tablist"
        aria-label="Evidence sections"
        className="flex items-center justify-between gap-2 px-3 border-b border-[#1F2D3D] bg-[#0E151F] overflow-x-auto"
      >
        <div className="flex items-center gap-1">
          {tabs.map((tab) => {
            const selected = activeTab === tab.id;
            return (
              <button
                key={tab.id}
                role="tab"
                type="button"
                aria-selected={selected}
                onClick={() => setActiveTab(tab.id)}
                className={`relative px-3 py-2.5 text-xs font-medium transition-colors whitespace-nowrap shrink-0 cursor-pointer ${
                  selected ? 'text-[#E8EEF5]' : 'text-[#98A9BC] hover:text-[#E8EEF5]'
                }`}
              >
                <span>{tab.label}</span>
                {tab.count !== undefined && (
                  <span className="ml-1.5 font-mono-tabular text-[11px] text-[#6C7F94]">
                    {tab.count}
                  </span>
                )}
                {selected && (
                  <span className="absolute bottom-0 left-2 right-2 h-[2px] bg-[#3B82F6]" />
                )}
              </button>
            );
          })}
        </div>

        <span className="hidden md:inline text-[11px] text-[#6C7F94] whitespace-nowrap">
          Select a timestamped row to locate it on the chart
        </span>
      </div>

      {/* TAB 1: LARGE TRADES */}
      {activeTab === 'trades' && noTape && (
        <div role="tabpanel" className="p-4 text-sm text-[#98A9BC]">Individual trades are unavailable from this source.</div>
      )}
      {activeTab === 'trades' && !noTape && (
        <div role="tabpanel" className="p-3 space-y-2.5">
          <div className="flex flex-wrap items-center justify-between gap-3">
            {/* Separate Kalshi Contract Tape vs BTC Exchange Spot Tape */}
            <div className="flex items-center gap-1 bg-[#0B1016] border border-[#1F2D3D] rounded p-0.5">
              <button
                type="button"
                onClick={() => setTradeVenueView('kalshi')}
                className={`px-2.5 py-1 text-xs font-medium rounded-sm transition-colors whitespace-nowrap cursor-pointer ${
                  tradeVenueView === 'kalshi'
                    ? 'bg-[#1D2B3B] text-[#E8EEF5]'
                    : 'text-[#98A9BC] hover:text-[#E8EEF5]'
                }`}
              >
                Kalshi contracts ({kalshiLargeTrades.length})
              </button>
              <button
                type="button"
                onClick={() => setTradeVenueView('btc_exchange')}
                className={`px-2.5 py-1 text-xs font-medium rounded-sm transition-colors whitespace-nowrap cursor-pointer ${
                  tradeVenueView === 'btc_exchange'
                    ? 'bg-[#1D2B3B] text-[#E8EEF5]'
                    : 'text-[#98A9BC] hover:text-[#E8EEF5]'
                }`}
              >
                BTC exchange spot ({btcSpotTrades.length})
              </button>
            </div>

            {tradeVenueView === 'kalshi' && (
              <div className="flex flex-wrap items-center gap-3 text-xs">
                <label className="flex items-center gap-1.5 text-[#98A9BC]">
                  <span>Min contracts</span>
                  <input
                    type="number"
                    min={1}
                    max={5000}
                    value={settings.minTradeContracts}
                    onChange={(e) =>
                      onUpdateTradeFilters(
                        Math.max(1, Number(e.target.value) || 1),
                        settings.minTradePremiumUsd
                      )
                    }
                    className="w-16 px-2 py-1 font-mono-tabular text-xs bg-[#0B1016] border border-[#1F2D3D] rounded-sm text-[#E8EEF5]"
                  />
                </label>
                <label className="flex items-center gap-1.5 text-[#98A9BC]">
                  <span>Min premium ($)</span>
                  <input
                    type="number"
                    min={0}
                    max={100000}
                    value={settings.minTradePremiumUsd}
                    onChange={(e) =>
                      onUpdateTradeFilters(
                        settings.minTradeContracts,
                        Math.max(0, Number(e.target.value) || 0)
                      )
                    }
                    className="w-16 px-2 py-1 font-mono-tabular text-xs bg-[#0B1016] border border-[#1F2D3D] rounded-sm text-[#E8EEF5]"
                  />
                </label>
              </div>
            )}
          </div>

          {tradeVenueView === 'kalshi' ? (
            <>
              <div className="overflow-x-auto border border-[#182330] rounded-sm">
                <table className="w-full text-xs border-collapse">
                  <thead>
                    <tr className="bg-[#0B1016] text-[#6C7F94] border-b border-[#182330] text-[11px]">
                      <th className="text-left font-medium px-2.5 py-2">UTC Time</th>
                      <th className="text-left font-medium px-2.5 py-2">Contract</th>
                      <th className="text-left font-medium px-2.5 py-2">Side</th>
                      <th className="text-right font-medium px-2.5 py-2">Price</th>
                      <th className="text-right font-medium px-2.5 py-2">Qty</th>
                      <th className="text-right font-medium px-2.5 py-2">Premium</th>
                      <th className="text-right font-medium px-2.5 py-2">Max payout</th>
                      <th className="text-left font-medium px-2.5 py-2">Venue</th>
                    </tr>
                  </thead>
                  <tbody className="divide-y divide-[#182330] font-mono-tabular">
                    {kalshiLargeTrades.length === 0 ? (
                      <tr>
                        <td colSpan={8} className="px-3 py-4 text-center font-sans text-[#98A9BC]">
                          No active-contract executions match current filters
                          {activeTicker ? ` for ${activeTicker}` : ''}. An inactive tape alone does
                          not indicate a broken connection.
                        </td>
                      </tr>
                    ) : (
                      kalshiLargeTrades.map((t) => (
                        <tr
                          key={t.trade_id}
                          onClick={() =>
                            onLocateTimestamp(
                              t.time_sec,
                              `${t.side} ${t.quantity} @ ${formatQuoteCents(t.price)}`
                            )
                          }
                          className="hover:bg-[#16202C] cursor-pointer transition-colors"
                        >
                          <td className="px-2.5 py-2 text-[#CBD5E1] whitespace-nowrap">
                            {formatUtcTime(t.timestamp, true)}
                          </td>
                          <td className="px-2.5 py-2 text-[#98A9BC] whitespace-nowrap">
                            {t.contract_ticker ?? UNAVAILABLE}
                          </td>
                          <td className="px-2.5 py-2 whitespace-nowrap font-semibold">
                            {t.side === 'YES' ? (
                              <span className="text-[#14B8A6]">YES</span>
                            ) : t.side === 'NO' ? (
                              <span className="text-[#F06464]">NO</span>
                            ) : (
                              <span className="text-[#98A9BC] font-normal">Unknown side</span>
                            )}
                          </td>
                          <td className="px-2.5 py-2 text-right text-[#E8EEF5]">
                            {formatQuoteCents(t.price)}
                          </td>
                          <td className="px-2.5 py-2 text-right text-[#E8EEF5]">{t.quantity}</td>
                          <td className="px-2.5 py-2 text-right text-[#E8EEF5]">
                            {t.premiumUsd !== null ? formatUsd(t.premiumUsd) : UNAVAILABLE}
                          </td>
                          <td className="px-2.5 py-2 text-right text-[#98A9BC]">
                            {t.maxPayoutUsd !== null ? formatUsd(t.maxPayoutUsd) : UNAVAILABLE}
                          </td>
                          <td className="px-2.5 py-2 font-sans text-[#98A9BC] whitespace-nowrap">
                            {t.venue}
                          </td>
                        </tr>
                      ))
                    )}
                  </tbody>
                </table>
              </div>
              <p className="text-[11px] text-[#6C7F94]">
                For a known quoted side, Premium = decimal contract price × quantity (distinct from
                $1/contract maximum payout). A large print does not identify a wallet, trader intent,
                or a guaranteed direction.
              </p>
            </>
          ) : (
            <>
              <div className="overflow-x-auto border border-[#182330] rounded-sm">
                <table className="w-full text-xs border-collapse">
                  <thead>
                    <tr className="bg-[#0B1016] text-[#6C7F94] border-b border-[#182330] text-[11px]">
                      <th className="text-left font-medium px-2.5 py-2">UTC Time</th>
                      <th className="text-left font-medium px-2.5 py-2">Aggressor</th>
                      <th className="text-right font-medium px-2.5 py-2">Spot Price</th>
                      <th className="text-right font-medium px-2.5 py-2">Size (BTC)</th>
                      <th className="text-right font-medium px-2.5 py-2">Notional</th>
                      <th className="text-left font-medium px-2.5 py-2">Exchange</th>
                    </tr>
                  </thead>
                  <tbody className="divide-y divide-[#182330] font-mono-tabular">
                    {btcSpotTrades.length === 0 ? (
                      <tr>
                        <td colSpan={6} className="px-3 py-4 text-center font-sans text-[#98A9BC]">
                          No BTC exchange spot trades present in the active dataset.
                        </td>
                      </tr>
                    ) : (
                      btcSpotTrades.map((t) => (
                        <tr
                          key={t.trade_id}
                          onClick={() =>
                            onLocateTimestamp(
                              t.time_sec,
                              `${t.venue} ${t.quantity} BTC @ ${formatUsd(t.price)}`
                            )
                          }
                          className="hover:bg-[#16202C] cursor-pointer transition-colors"
                        >
                          <td className="px-2.5 py-2 text-[#CBD5E1] whitespace-nowrap">
                            {formatUtcTime(t.timestamp, true)}
                          </td>
                          <td className="px-2.5 py-2 font-semibold">
                            {t.side === 'BUY' ? (
                              <span className="text-[#14B8A6]">BUY</span>
                            ) : t.side === 'SELL' ? (
                              <span className="text-[#F06464]">SELL</span>
                            ) : (
                              <span className="text-[#98A9BC] font-normal">Unknown</span>
                            )}
                          </td>
                          <td className="px-2.5 py-2 text-right text-[#E8EEF5]">
                            {formatUsd(t.price)}
                          </td>
                          <td className="px-2.5 py-2 text-right text-[#E8EEF5]">
                            {t.quantity.toFixed(8)}
                          </td>
                          <td className="px-2.5 py-2 text-right text-[#E8EEF5]">
                            {formatUsd(t.premiumUsd)}
                          </td>
                          <td className="px-2.5 py-2 font-sans text-[#98A9BC] whitespace-nowrap">
                            {t.venue}
                          </td>
                        </tr>
                      ))
                    )}
                  </tbody>
                </table>
              </div>
              <p className="text-[11px] text-[#6C7F94]">
                BTC exchange spot prints are kept strictly separate from Kalshi KXBTC15M contract
                executions.
              </p>
            </>
          )}
        </div>
      )}

      {/* TAB 2: DECISIONS (One row per market contract with expandable timestamped updates) */}
      {activeTab === 'decisions' && (
        <div role="tabpanel" className="p-3 space-y-2">
          <div className="overflow-x-auto border border-[#182330] rounded-sm">
            <table className="w-full text-xs border-collapse">
              <thead>
                <tr className="bg-[#0B1016] text-[#6C7F94] border-b border-[#182330] text-[11px]">
                  <th className="text-left font-medium px-2.5 py-2">Contract</th>
                  <th className="text-left font-medium px-2.5 py-2">Latest UTC</th>
                  <th className="text-left font-medium px-2.5 py-2">Displayed call</th>
                  <th className="text-right font-medium px-2.5 py-2">Model UP</th>
                  <th className="text-right font-medium px-2.5 py-2">YES Edge</th>
                  <th className="text-right font-medium px-2.5 py-2">NO Edge</th>
                  <th className="text-left font-medium px-2.5 py-2">Source claim</th>
                  <th className="text-right font-medium px-2.5 py-2">Updates</th>
                </tr>
              </thead>
              <tbody className="divide-y divide-[#182330]">
                {decisionHistory.length === 0 ? (
                  <tr>
                    <td colSpan={8} className="px-3 py-4 text-center text-[#98A9BC]">
                      No decision reports recorded up to the active clock.
                    </td>
                  </tr>
                ) : (
                  decisionHistory.map((entry) => {
                    const isExpanded = expandedTicker === entry.contract_ticker;
                    const disp = entry.latestEvaluated.displayedRecommendation;
                    return (
                      <tr
                        key={entry.contract_ticker}
                        className="hover:bg-[#16202C] transition-colors"
                      >
                        <td className="px-2.5 py-2 font-mono-tabular whitespace-nowrap">
                          <div className="flex items-center gap-1.5">
                            <button
                              type="button"
                              aria-expanded={isExpanded}
                              aria-label={`Toggle timestamped updates for ${entry.contract_ticker}`}
                              onClick={() =>
                                setExpandedTicker(isExpanded ? null : entry.contract_ticker)
                              }
                              className="p-0.5 text-[#98A9BC] hover:text-[#E8EEF5] cursor-pointer"
                            >
                              {isExpanded ? (
                                <ChevronDown className="w-3.5 h-3.5" />
                              ) : (
                                <ChevronRight className="w-3.5 h-3.5" />
                              )}
                            </button>
                            <button
                              type="button"
                              onClick={() =>
                                onLocateTimestamp(
                                  entry.latestTimestamp,
                                  `${entry.contract_ticker} decision`
                                )
                              }
                              className="text-left text-[#E8EEF5] hover:text-[#60A5FA] font-medium cursor-pointer"
                            >
                              {entry.contract_ticker}
                            </button>
                          </div>
                          {isExpanded && (
                            <div className="mt-2 ml-5 space-y-1 border-t border-[#1F2D3D] pt-1.5 text-[11px]">
                              {entry.updates.map((u) => (
                                <div
                                  key={u.timestamp}
                                  className="flex flex-wrap items-center gap-x-2 text-[#98A9BC]"
                                >
                                  <button
                                    type="button"
                                    onClick={() =>
                                      onLocateTimestamp(
                                        u.timestamp,
                                        `${entry.contract_ticker} update`
                                      )
                                    }
                                    className="text-[#60A5FA] hover:underline cursor-pointer"
                                  >
                                    {formatUtcTime(u.timestamp, true)}
                                  </button>
                                  <span className="text-[#E8EEF5]">{u.displayedRecommendation}</span>
                                  <span>
                                    (raw: {u.rawRecommendation} · YES{' '}
                                    {formatEdgeCents(u.yesNetEdge, { signedPositive: true })})
                                  </span>
                                </div>
                              ))}
                            </div>
                          )}
                        </td>
                        <td className="px-2.5 py-2 font-mono-tabular text-[#CBD5E1] whitespace-nowrap align-top">
                          {formatUtcTime(entry.latestTimestamp, true)}
                        </td>
                        <td className="px-2.5 py-2 font-mono-tabular font-semibold whitespace-nowrap align-top">
                          <span
                            className={
                              disp === 'BUY YES'
                                ? 'text-[#14B8A6]'
                                : disp === 'BUY NO'
                                  ? 'text-[#F06464]'
                                  : entry.latestEvaluated.isSuppressed
                                    ? 'text-[#F59E0B]'
                                    : 'text-[#CBD5E1]'
                            }
                          >
                            {disp}
                          </span>
                          {entry.latestEvaluated.isSuppressed && (
                            <span className="block text-[10px] font-sans font-normal text-[#F59E0B]">
                              Suppressed (raw: {entry.latestRaw.recommendation})
                            </span>
                          )}
                        </td>
                        <td className="px-2.5 py-2 font-mono-tabular text-right text-[#E8EEF5] align-top">
                          {formatProbabilityPct(entry.latestRaw.model_probability_up)}
                        </td>
                        <td className="px-2.5 py-2 font-mono-tabular text-right text-[#E8EEF5] align-top">
                          {formatEdgeCents(entry.latestRaw.yes_net_edge, { signedPositive: true })}
                        </td>
                        <td className="px-2.5 py-2 font-mono-tabular text-right text-[#E8EEF5] align-top">
                          {formatEdgeCents(entry.latestRaw.no_net_edge, { signedPositive: true })}
                        </td>
                        <td className="px-2.5 py-2 text-[#98A9BC] align-top">
                          {entry.latestRaw.settlement_index_source ?? UNAVAILABLE}
                        </td>
                        <td className="px-2.5 py-2 font-mono-tabular text-right text-[#98A9BC] align-top">
                          {entry.updateCount}
                        </td>
                      </tr>
                    );
                  })
                )}
              </tbody>
            </table>
          </div>
          <p className="text-[11px] text-[#6C7F94]">
            Displayed once per 15-minute contract with subsequent tick updates nested underneath.
            Individual ticks are never counted as separate trades.
          </p>
        </div>
      )}

      {/* TAB 3: PAPER RESULTS (Isolated Active Session + Dated Dec 9, 2026 Historical Benchmark) */}
      {activeTab === 'performance' && (
        <div role="tabpanel" aria-label="Paper results">
          {experimentEnabled && (
            <div className="flex flex-wrap gap-1 p-3 pb-0" role="group" aria-label="Paper results view">
              {['Paper tracker', 'Forward experiment'].map((label, index) => (
                <button key={label} ref={index ? experimentButton : undefined} type="button"
                  aria-pressed={showExperiment === Boolean(index)} onClick={() => setShowExperiment(Boolean(index))}
                  className="scroll-mt-14 cursor-pointer rounded border border-[#34465A] px-3 py-2 text-xs text-[#ADC0D5] hover:bg-[#182330] aria-pressed:border-[#599AF7] aria-pressed:bg-[#19304E] aria-pressed:text-[#DCEBFF]">
                  {label}
                </button>
              ))}
            </div>
          )}
          {experimentEnabled && showExperiment ? (
            <ForwardExperiment clockMs={clockMs} onReady={jumpRequested ? jumpToResults : undefined} />
          ) : (
        <div className="p-3 grid grid-cols-1 lg:grid-cols-2 gap-3">
          {paper ? <PaperPositions paper={paper} now={clockMs} /> : paperStatus &&
            <p role="status" className="p-2 text-xs text-[#FCD584] lg:col-span-2">{paperStatus} · No ledger loaded</p>}
          {/* Active Session Summary (strictly separated by provenance) */}
          <div className="min-w-0 bg-[#0B1016] border border-[#182330] rounded-sm p-3 space-y-2.5">
            <div className="flex items-center justify-between gap-2 border-b border-[#182330] pb-2">
              <div>
                <h3 className="text-xs font-semibold text-[#E8EEF5]">
                  {paper ? 'Paper ledger' : 'Active session'} —{' '}
                  {provenance === 'demo'
                    ? 'Synthetic Demo'
                    : provenance === 'imported'
                      ? 'Local Import'
                      : 'Connected Read-Only'}
                </h3>
                <div className="text-[11px] font-mono-tabular text-[#6C7F94] mt-0.5">
                  {performance.timePeriodLabel}
                </div>
              </div>
              <span className="text-[11px] font-mono-tabular text-[#98A9BC]">
                {paper ? 'Forward simulation' : 'Isolated bucket'}
              </span>
            </div>

            <div className="grid grid-cols-2 sm:grid-cols-3 gap-2 text-xs">
              <div className="bg-[#111923] border border-[#182330] rounded-sm p-2">
                <div className="text-[11px] text-[#6C7F94]">{paper ? 'Attempted windows' : 'Independent contracts'}</div>
                <div className="font-mono-tabular text-sm font-semibold text-[#E8EEF5] mt-0.5">
                  {performance.prespecifiedForecasts}
                </div>
              </div>
              <div className="bg-[#111923] border border-[#182330] rounded-sm p-2">
                <div className="text-[11px] text-[#6C7F94]">Closed paper pos.</div>
                <div className="font-mono-tabular text-sm font-semibold text-[#E8EEF5] mt-0.5">
                  {performance.closedPaperPositions}
                </div>
              </div>
              <div className="bg-[#111923] border border-[#182330] rounded-sm p-2">
                <div className="text-[11px] text-[#6C7F94]">Unresolved / Missing</div>
                <div className="font-mono-tabular text-sm font-semibold text-[#E8EEF5] mt-0.5">
                  {performance.unresolvedExits} / {performance.missingMarkets}
                </div>
              </div>
              <div className="bg-[#111923] border border-[#182330] rounded-sm p-2">
                <div className="text-[11px] text-[#6C7F94]">After-cost P&amp;L</div>
                <div className="font-mono-tabular text-sm font-semibold text-[#E8EEF5] mt-0.5">
                  {performance.afterCostPnlUsd !== null
                    ? formatSignedPnlUsd(performance.afterCostPnlUsd)
                    : UNAVAILABLE}
                </div>
              </div>
              <div className="bg-[#111923] border border-[#182330] rounded-sm p-2">
                <div className="text-[11px] text-[#6C7F94]">Max drawdown</div>
                <div className="font-mono-tabular text-sm font-semibold text-[#E8EEF5] mt-0.5">
                  {performance.maxDrawdownUsd !== null
                    ? formatUsd(performance.maxDrawdownUsd)
                    : UNAVAILABLE}
                </div>
              </div>
              <div className="bg-[#111923] border border-[#182330] rounded-sm p-2">
                <div className="text-[11px] text-[#6C7F94]">Finalized calibration</div>
                <div className="font-mono-tabular text-sm font-semibold text-[#E8EEF5] mt-0.5">
                  {performance.calibrationAccuracyPct !== null
                    ? `${performance.calibrationAccuracyPct}% (n=${performance.finalizedCalibrationCount})`
                    : UNAVAILABLE}
                </div>
              </div>
            </div>

            {paper && !performance.closes.length
              ? <p className="text-xs text-[#ADC0D5]">Net history appears after the first confirmed settlement.</p>
              : <PaperHistory summary={performance} />}
            <p className="text-[11px] leading-snug text-[#A7B8CA]">{performance.exclusionsNote}</p>
          </div>

          {/* Isolated Historical Benchmark: Dec 9, 2026 Forward Packet */}
          <div className="bg-[#0B1016] border border-[#2C3E52] rounded-sm p-3 space-y-2.5">
            <div className="flex items-start justify-between gap-2 border-b border-[#182330] pb-2">
              <div>
                <h3 className="text-xs font-semibold text-[#E8EEF5]">
                  {DEC_9_2026_FORWARD_BENCHMARK.title}
                </h3>
                <div className="text-[11px] text-[#6C7F94] mt-0.5">
                  Isolated historical aggregate · Never mixed into active session
                </div>
              </div>
              <span className="font-mono-tabular text-[11px] text-[#F59E0B] whitespace-nowrap">
                {DEC_9_2026_FORWARD_BENCHMARK.dateUtc}
              </span>
            </div>

            <div className="flex flex-wrap items-center gap-x-4 gap-y-1 text-xs font-mono-tabular text-[#CBD5E1]">
              <span>Scheduled: {DEC_9_2026_FORWARD_BENCHMARK.scheduledWindows}</span>
              <span>Usable: {DEC_9_2026_FORWARD_BENCHMARK.usableWindows}</span>
              <span className="text-[#F59E0B]">
                Missing: {DEC_9_2026_FORWARD_BENCHMARK.missingWindows}
              </span>
              <span className="text-[#98A9BC]">
                Coverage: {DEC_9_2026_FORWARD_BENCHMARK.coveragePct}%
              </span>
            </div>

            <div className="border border-[#182330] rounded-sm overflow-hidden">
              <table className="w-full text-xs font-mono-tabular border-collapse">
                <thead>
                  <tr className="bg-[#111923] text-[#6C7F94] border-b border-[#182330] text-[11px]">
                    <th className="text-left font-medium px-2 py-1.5">Hypothetical rule</th>
                    <th className="text-right font-medium px-2 py-1.5">$1 Target hits</th>
                    <th className="text-right font-medium px-2 py-1.5">Closed</th>
                    <th className="text-right font-medium px-2 py-1.5">Sim closed P&amp;L</th>
                  </tr>
                </thead>
                <tbody className="divide-y divide-[#182330]">
                  {DEC_9_2026_FORWARD_BENCHMARK.strategies.map((s) => (
                    <tr key={s.name}>
                      <td className="px-2 py-1.5 font-sans text-[#E8EEF5]">{s.name}</td>
                      <td className="px-2 py-1.5 text-right text-[#CBD5E1]">{s.targetHits}</td>
                      <td className="px-2 py-1.5 text-right text-[#CBD5E1]">{s.closedPositions}</td>
                      <td className="px-2 py-1.5 text-right font-semibold text-[#F06464]">
                        {formatSignedPnlUsd(s.simulatedClosedPnlUsd)}
                      </td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>

            <ul className="space-y-1 text-[11px] text-[#98A9BC] leading-snug">
              {DEC_9_2026_FORWARD_BENCHMARK.caveats.map((c) => (
                <li key={c} className="flex items-start gap-1.5">
                  <Info className="w-3 h-3 text-[#F59E0B] shrink-0 mt-0.5" aria-hidden="true" />
                  <span>{c}</span>
                </li>
              ))}
            </ul>
          </div>
        </div>
          )}
        </div>
      )}

      {/* TAB 4: FEED HEALTH (Per-feed source timestamps & independent freshness policies) */}
      {activeTab === 'health' && (
        <div role="tabpanel" className="p-3 space-y-2">
          <div className="overflow-x-auto border border-[#182330] rounded-sm">
            <table className="w-full text-xs border-collapse">
              <thead>
                <tr className="bg-[#0B1016] text-[#6C7F94] border-b border-[#182330] text-[11px]">
                  <th className="text-left font-medium px-2.5 py-2">Feed</th>
                  <th className="text-left font-medium px-2.5 py-2">Status</th>
                  <th className="text-left font-medium px-2.5 py-2">Source</th>
                  <th className="text-left font-medium px-2.5 py-2">Source UTC</th>
                  <th className="text-right font-medium px-2.5 py-2">Source age</th>
                  <th className="text-right font-medium px-2.5 py-2">Policy</th>
                  <th className="text-left font-medium px-2.5 py-2">Notes</th>
                </tr>
              </thead>
              <tbody className="divide-y divide-[#182330]">
                {feeds.map((f) => {
                  const Icon =
                    f.status === 'healthy'
                      ? CheckCircle2
                      : f.status === 'disconnected'
                        ? WifiOff
                        : f.status === 'inactive_ok'
                          ? Clock
                          : AlertTriangle;

                  const tone =
                    f.status === 'healthy'
                      ? 'text-[#14B8A6]'
                      : f.status === 'inactive_ok'
                        ? 'text-[#98A9BC]'
                        : f.status === 'disconnected'
                          ? 'text-[#F06464]'
                          : 'text-[#F59E0B]';

                  const statusLabel =
                    f.status === 'healthy'
                      ? 'Nominal'
                      : f.status === 'inactive_ok'
                        ? 'Quiet (OK)'
                        : f.status === 'stale'
                          ? 'Stale'
                          : f.status === 'degraded'
                            ? 'Degraded'
                            : f.status === 'disconnected'
                              ? 'Disconnected'
                              : 'Unavailable';

                  return (
                    <tr key={f.feed}>
                      <td className="px-2.5 py-2 font-medium text-[#E8EEF5] whitespace-nowrap">
                        {f.label}
                      </td>
                      <td className={`px-2.5 py-2 font-medium whitespace-nowrap ${tone}`}>
                        <span className="inline-flex items-center gap-1">
                          <Icon className="w-3.5 h-3.5 shrink-0" aria-hidden="true" />
                          {statusLabel}
                        </span>
                      </td>
                      <td className="px-2.5 py-2 font-mono-tabular text-[#98A9BC] whitespace-nowrap">
                        {f.source}
                      </td>
                      <td className="px-2.5 py-2 font-mono-tabular text-[#CBD5E1] whitespace-nowrap">
                        {formatUtcTime(f.sourceTimestampUtc, true)}
                      </td>
                      <td className="px-2.5 py-2 font-mono-tabular text-right text-[#E8EEF5] whitespace-nowrap">
                        {formatAgeSeconds(f.ageSeconds)}
                      </td>
                      <td className="px-2.5 py-2 font-mono-tabular text-right text-[#6C7F94] whitespace-nowrap">
                        ≤ {f.thresholdSeconds}s
                      </td>
                      <td className="px-2.5 py-2 text-[#98A9BC]">{f.detail}</td>
                    </tr>
                  );
                })}
              </tbody>
            </table>
          </div>
          <p className="text-[11px] text-[#6C7F94]">
            Freshness is evaluated from upstream source timestamps against the active clock, not
            merely HTTP receipt time. Decision timeout defaults to 30s for a 10–15s monitor cadence.
          </p>
        </div>
      )}
    </section>
  );
}
