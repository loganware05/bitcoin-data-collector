import { ResearchClock } from './components/ResearchClock';
import { usePaper } from './state/usePaper';
import { ArchivePicker } from './components/ArchivePicker';
import { LiquidityMap } from './components/LiquidityMap';
import { DepthPanel, MarketPanels } from './components/MarketPanels';
import { Lock, Settings } from 'lucide-react';
import { lazy, Suspense } from 'react';
import { DecisionRail } from './components/DecisionRail';
import { EvidenceModal } from './components/EvidenceModal';
import { Header } from './components/Header';
import { LowerEvidencePanel } from './components/LowerEvidencePanel';
import { MarketSummaryBar } from './components/MarketSummaryBar';
import { ReplayBar } from './components/ReplayBar';
import { SettingsModal } from './components/SettingsModal';
import { useTerminalStore } from './state/useTerminalStore';

const CandleChart = lazy(async () => ({ default: (await import('./components/CandleChart')).CandleChart }));

const SignalResearch = lazy(async () => ({ default: (await import('./components/SignalResearch')).SignalResearch }));

export default function App() {
  const store = useTerminalStore();
  const { snapshot } = store;
  const local = store.bridgeStatus.localCollector && snapshot.provenance === 'connected';

  const experimentEnabled = Boolean(local && store.view === 'terminal' && store.dataMode === 'connected'
    && store.bridgeStatus.allowedEndpoints.includes('/experiment'));
  const { paper, paperStatus } = usePaper(Boolean(local && store.bridgeStatus.allowedEndpoints.includes('/paper')));
  if (!store.ready) return <main role="status" className="p-5">Checking data source…</main>;
  const publicData = local && store.bridgeStatus.marketFeeds;
  const sampled = snapshot.candlesMode === 'sampled_decisions_only';
  const candleState = snapshot.feeds.find(feed => feed.feed === 'candles')?.status;
  return (
    <div className="min-h-screen bg-[#0B1016] text-[#E8EEF5] flex flex-col">
      {/* Compact 52px Header */}
      <Header
        view={store.view}
        onChangeView={store.setView}
        dataMode={store.dataMode}
        onChangeDataMode={store.setDataMode}
        provenance={snapshot.provenance}
        healthSummary={snapshot.healthSummary}
        onOpenSettings={() => store.setSettingsModalOpen(true)}
      />

      {local && store.dataMode === 'connected' && store.view === 'terminal'
        && store.bridgeStatus.allowedEndpoints.includes('/research-clock') && <ResearchClock />}

      {/* Connected Mode Disabled Banner (never silently falls back to Demo) */}
      {store.view === 'terminal' && store.dataMode === 'connected' && !store.bridgeStatus.enabled && (
        <div
          data-testid="connected-disabled-banner"
          className="bg-[#16202C] border-b border-[#F59E0B]/40 px-3 sm:px-4 py-2 flex flex-wrap items-center justify-between gap-2 text-xs"
        >
          <div className="flex items-center gap-2 text-[#FDE68A]">
            <Lock className="w-3.5 h-3.5 text-[#F59E0B] shrink-0" aria-hidden="true" />
            <span>
              <strong>Connected read-only mode disabled:</strong> {store.bridgeStatus.reason}
            </span>
          </div>
          <div className="flex items-center gap-2">
            <button
              type="button"
              onClick={() => store.setSettingsModalOpen(true)}
              className="inline-flex items-center gap-1 px-2.5 py-1 text-[11.5px] font-medium bg-[#1D2B3B] hover:bg-[#27394F] text-[#E8EEF5] border border-[#334861] rounded-sm cursor-pointer"
            >
              <Settings className="w-3 h-3" aria-hidden="true" />
              Bridge setup
            </button>
            <button
              type="button"
              onClick={() => store.setDataMode('demo')}
              className="px-2.5 py-1 text-[11.5px] font-medium bg-[#0B1016] hover:bg-[#111923] text-[#98A9BC] hover:text-[#E8EEF5] border border-[#1F2D3D] rounded-sm cursor-pointer"
            >
              Return to Demo
            </button>
          </div>
        </div>
      )}

      {local && (
        <div role="status" className="flex flex-wrap items-center gap-x-4 gap-y-1 px-4 py-2 text-xs bg-[#111923] border-b border-[#1F2D3D]">
          <strong className="text-[#93C5FD]">Local monitor</strong>
          <span className={store.remoteLastError ? 'text-[#FDE68A]' : 'text-[#CBD5E1]'}>
            {store.remoteLastError ?? (snapshot.evaluated.raw
              ? 'Report at ' + new Date(snapshot.evaluated.raw.timestamp).toISOString().slice(11, 19) + ' UTC'
              : 'Loading the current window…')}
            <span className="md:hidden"> · {snapshot.healthSummary.label}</span>
          </span>
          <span className="text-[#ADC0D5]">Paper · {paperStatus}</span>
          {experimentEnabled && <a className="text-[#93C5FD] underline underline-offset-4" href="#forward-experiment">
            Forward experiment
          </a>}
          {publicData ? (
            <div className="sm:ml-auto flex flex-wrap items-center gap-1">
              {candleState !== 'healthy' && (
                <span className="mr-2 text-[#FCD584]">{store.marketFailed ? 'Public feeds unavailable' :
                  store.market ? 'Coinbase candles ' + candleState : 'Waiting for market data'}</span>
              )}
              <button disabled={candleState !== 'healthy'} aria-pressed={!sampled}
                className="rounded px-2 py-1 cursor-pointer aria-pressed:bg-[#25374C] disabled:opacity-60"
                onClick={() => store.setShowSettlement(false)}>Coinbase BTC-USD · 1m</button>
              <button aria-pressed={sampled} className="rounded px-2 py-1 cursor-pointer aria-pressed:bg-[#25374C]"
                onClick={() => store.setShowSettlement(true)}>Settlement samples</button>
            </div>
          ) : <span className="sm:ml-auto text-[#98A9BC]">Offline · Public feeds disabled</span>}
        </div>
      )}

      {/* Replay & Local Import Controls Bar */}
      {store.view === 'replay' && (
        <ReplayBar
          archive={store.bridgeStatus.localCollector && <ArchivePicker key={store.importedBundle?.imported_at_utc}
            onLoad={store.importLocalFile} />}
          bundle={store.activeReplayBundle}
          hasCustomImport={store.importedBundle !== null}
          importStatus={store.importStatus}
          clockMs={store.replayClockMs}
          minClockMs={store.replayBounds.minClockMs}
          maxClockMs={store.replayBounds.maxClockMs}
          playing={store.replayPlaying}
          speed={store.replaySpeed}
          windows={store.replayWindows}
          activeTicker={snapshot.evaluated.raw?.contract_ticker ?? null}
          onTogglePlay={() => store.setReplayPlaying((p) => !p)}
          onChangeSpeed={store.setReplaySpeed}
          onScrub={(ms) => {
            store.setReplayPlaying(false);
            store.setReplayClockMs(ms);
          }}
          onStepSeconds={(delta) => {
            store.setReplayPlaying(false);
            store.stepReplaySeconds(delta);
          }}
          onSelectWindow={store.jumpReplayToWindow}
          onJumpToDecision={store.jumpReplayToNextDecision}
          onImportFile={store.importLocalFile}
          onClearImport={store.clearImportedBundle}
          onExportWindow={store.exportCurrentWindowJson}
        />
      )}

      {/* Shallow Market Summary Bar (Countdown & status first on mobile) */}
      <MarketSummaryBar
        evaluated={snapshot.evaluated}
        spotPrice={snapshot.spotPrice}
        spotSource={snapshot.spotSource}
      />

      {/* Main Content Area: ~70/30 Chart & Decision Split on Desktop, Stacked below 900px */}
      <main className="flex-1 p-3 sm:p-3.5 space-y-3 max-w-[1680px] w-full mx-auto">
        {store.bridgeStatus.localCollector && store.bridgeStatus.allowedEndpoints.includes('/research') && (
          <Suspense fallback={null}>
            <SignalResearch clock={snapshot.clockMs} active={snapshot.evaluated.raw}
              mode={store.view === 'replay' ? 'replay' : store.dataMode}
              rows={snapshot.allVisibleDecisions} synthetic={snapshot.provenance === 'demo'}
              replay={store.activeReplayBundle.research} />
          </Suspense>
        )}
        <div className="grid grid-cols-1 min-[900px]:grid-cols-12 gap-3 items-stretch">
          <div className="min-[900px]:col-span-8 xl:col-span-8 flex flex-col">
            <Suspense fallback={<div role="status" className="p-4">Loading chart…</div>}>
              <CandleChart
                key={store.view + snapshot.provenance + snapshot.candlesMode}
                candles={sampled ? [] : snapshot.candles}
                candlesMode={snapshot.candlesMode}
                sampledDecisionPoints={snapshot.sampledDecisionPoints}
                evaluated={snapshot.evaluated}
                levels={snapshot.levels}
                trades={snapshot.trades}
                clockMs={snapshot.clockMs}
                provenance={snapshot.provenance}
                showDemoControls={store.view === 'terminal' && store.dataMode === 'demo'}
                demoScenario={store.demoScenario}
                demoPlaying={store.demoPlaying}
                onToggleDemoPlay={() => store.setDemoPlaying((p) => !p)}
                onRestartDemo={store.restartDemo}
                onStepDemoSeconds={store.stepDemoSeconds}
                onSelectDemoScenario={store.selectDemoScenario}
                chartFocus={store.chartFocus}
                chartNotice={store.chartNotice}
                onClearNotice={() => store.setChartNotice(null)}
              />
            </Suspense>
          </div>

          <div className="min-[900px]:col-span-4 xl:col-span-4 flex flex-col">
            <DecisionRail
              experimentClock={experimentEnabled ? snapshot.clockMs : undefined}
              evaluated={snapshot.evaluated}
              provenance={snapshot.provenance}
              demoScenario={store.demoScenario}
              onInspectEvidence={() => store.setEvidenceModalOpen(true)}
              onExportWindow={store.exportCurrentWindowJson}
              onRestoreFeed={store.restoreDemoFeed}
            />
          </div>
        </div>

        {publicData && <MarketPanels market={store.market} clock={snapshot.clockMs}
          waiting={!snapshot.evaluated.raw} failed={store.marketFailed} />}

        {(publicData || (store.view === 'replay' && !!store.activeReplayBundle.books?.length)) && (
          <div className={publicData ? '' : 'grid grid-cols-1 gap-3 lg:grid-cols-2'}>
            {!publicData && <DepthPanel replay book={snapshot.books.at(-1) ?? null} clock={snapshot.clockMs}
              available={!!snapshot.books.length} message="No recorded depth at this replay time" />}
            <LiquidityMap key={store.view + snapshot.evaluated.raw?.contract_ticker} books={snapshot.books}
              start={Math.floor(snapshot.clockMs / 900000) * 900000} />
          </div>
        )}

        {/* Lower Evidence, Trades, Paper Results & Feed Health Panel */}
        <LowerEvidencePanel
          key={store.view + snapshot.provenance}
          trades={snapshot.trades}
          activeTicker={snapshot.evaluated.raw?.contract_ticker ?? null}
          decisionHistory={snapshot.decisionHistory}
          performance={paper?.performance ?? snapshot.performance}
          experimentEnabled={experimentEnabled}
          paper={paper}
          paperStatus={local ? paperStatus : undefined}
          clockMs={snapshot.clockMs}
          feeds={snapshot.feeds}
          provenance={snapshot.provenance}
          settings={store.settings}
          onUpdateTradeFilters={(minTradeContracts, minTradePremiumUsd) =>
            store.setSettings((prev) => ({
              ...prev,
              minTradeContracts,
              minTradePremiumUsd,
            }))
          }
          onLocateTimestamp={store.locateTimestampOnChart}
        />
      </main>

      {/* Modals */}
      <EvidenceModal
        open={store.evidenceModalOpen}
        onClose={() => store.setEvidenceModalOpen(false)}
        evaluated={snapshot.evaluated}
        provenance={snapshot.provenance}
        clockMs={snapshot.clockMs}
        onExportWindow={store.exportCurrentWindowJson}
      />

      <SettingsModal
        open={store.settingsModalOpen}
        onClose={() => store.setSettingsModalOpen(false)}
        settings={store.settings}
        onChangeSettings={store.setSettings}
        bridgeStatus={store.bridgeStatus}
      />
    </div>
  );
}
