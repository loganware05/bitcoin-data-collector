import { visibleBooks } from '../domain/depth';
import { useLocalMarket } from './useLocalMarket';
import { useCallback, useEffect, useMemo, useRef, useState } from 'react';
import {
  DEFAULT_SETTINGS,
  evaluateFeedHealth,
  parseUtcMs,
  summarizeConnectionHealth,
} from '../domain/clock';
import { buildContractDecisionHistory, evaluateDecisionReport } from '../domain/decision';
import { buildWindowExportArtifact, parseImportedContent } from '../domain/evidence';
import { computeDynamicLevels } from '../domain/levels';
import { computeSessionPerformance } from '../domain/performance';
import { deduplicateTrades } from '../domain/trades';
import type {
  AppView,
  BridgeStatusResponse,
  Candle,
  DataMode,
  DemoScenarioId,
  ImportValidationResult,
  RawDecisionReport,
  RecordProvenance,
  ReplayBundle,
  TerminalSettings,
  TradeRecord,
} from '../domain/types';
import { OPENING_CLOCK_MS, getDemoDataset, resolveDemoActiveReport } from '../providers/demo';
import {
  computeBackoffMs,
  fetchBridgeStatus,
  fetchLocalHistory,
  fetchRemoteCandles,
  fetchRemoteDecision,
  fetchRemoteHealth,
  fetchRemoteTrades,
} from '../providers/remote';
import { extractReplayWindows, getBundleTimeBounds, sliceBundleAtClock } from '../providers/replay';

const MAX_BUFFERED_CANDLES = 360;
const MAX_BUFFERED_TRADES = 400;
const MAX_BUFFERED_DECISIONS = 200;

export interface ChartFocusRequest {
  timeSec: number;
  nonce: number;
  label: string;
}

export function useTerminalStore() {
  const demoData = useMemo(() => getDemoDataset(), []);

  // Core navigation & mode state
  const [view, setView] = useState<AppView>('terminal');
  const [dataMode, setDataMode] = useState<DataMode>('demo');
  const [settings, setSettings] = useState<TerminalSettings>(DEFAULT_SETTINGS);

  // Demo clock & scenario state (paused initially on exact opening fixture 14:08:18Z so 06:42 is crisp and deterministic)
  const [demoScenario, setDemoScenario] = useState<DemoScenarioId>('no_trade');
  const [demoClockMs, setDemoClockMs] = useState<number>(OPENING_CLOCK_MS);
  const [demoPlaying, setDemoPlaying] = useState<boolean>(false);

  // Replay state (defaults to demo bundle until user imports a local JSON/JSONL/bundle)
  const [importedBundle, setImportedBundle] = useState<ReplayBundle | null>(null);
  const [importStatus, setImportStatus] = useState<ImportValidationResult | null>(null);
  const [replayClockMs, setReplayClockMs] = useState<number>(OPENING_CLOCK_MS);
  const [replayPlaying, setReplayPlaying] = useState<boolean>(false);
  const [replaySpeed, setReplaySpeed] = useState<1 | 5 | 15>(1);

  // Connected read-only mode state (isolated from Demo and Imported)
  const [ready, setReady] = useState(false);
  const [bridgeStatus, setBridgeStatus] = useState<BridgeStatusResponse>({
    configured: false,
    enabled: false,
    sharedPreviewBlocked: false,
    reason: 'Checking read-only bridge configuration...',
    allowedEndpoints: [
      '/v1/decision/latest',
      '/v1/candles?interval=1m',
      '/v1/trades',
      '/v1/health',
    ],
    configuredOriginHost: null,
  });
  const [remoteClockMs, setRemoteClockMs] = useState<number>(() => Date.now());
  const [remoteDecisions, setRemoteDecisions] = useState<RawDecisionReport[]>([]);
  const [remoteCandles, setRemoteCandles] = useState<Candle[]>([]);
  const [remoteTrades, setRemoteTrades] = useState<TradeRecord[]>([]);
  const [remoteDisconnected, setRemoteDisconnected] = useState<boolean>(true);
  const [remoteLastError, setRemoteLastError] = useState<string | null>(null);
  const [remoteReceivedUtc, setRemoteReceivedUtc] = useState<{
    decision: string | null;
    candles: string | null;
    trades: string | null;
  }>({ decision: null, candles: null, trades: null });
  const [remoteFeedErrors, setRemoteFeedErrors] = useState<{
    candles: boolean;
    trades: boolean;
  }>({ candles: false, trades: false });

  // UI modals & chart focus
  const [evidenceModalOpen, setEvidenceModalOpen] = useState<boolean>(false);
  const [settingsModalOpen, setSettingsModalOpen] = useState<boolean>(false);
  const [chartFocus, setChartFocus] = useState<ChartFocusRequest | null>(null);
  const [chartNotice, setChartNotice] = useState<string | null>(null);

  // Fetch server read-only bridge status once on mount
  useEffect(() => {
    const controller = new AbortController();
    fetchBridgeStatus(controller.signal).then((status) => {
      if (controller.signal.aborted) return;
      setBridgeStatus(status);
      if (status.localCollector || status.statusUnavailable) setDataMode('connected');
      setReady(true);
    });
    return () => controller.abort();
  }, []);

  // Demo clock ticker (1s simulated intervals when playing)
  useEffect(() => {
    if (view !== 'terminal' || dataMode !== 'demo' || !demoPlaying) return;
    const id = window.setInterval(() => {
      setDemoClockMs((prev) => {
        const maxDemo = Date.parse('2026-12-09T14:46:00Z');
        if (prev >= maxDemo) {
          setDemoPlaying(false);
          return maxDemo;
        }
        return prev + 1000;
      });
    }, 1000);
    return () => window.clearInterval(id);
  }, [view, dataMode, demoPlaying]);

  // Active replay bundle (strictly isolated: imported if loaded, else demo sample bundle)
  const activeReplayBundle = importedBundle ?? demoData.bundle;
  const replayBounds = useMemo(() => getBundleTimeBounds(activeReplayBundle), [activeReplayBundle]);
  const replayWindows = useMemo(() => extractReplayWindows(activeReplayBundle), [activeReplayBundle]);

  // Replay clock ticker (1x / 5x / 15x speed)
  useEffect(() => {
    if (view !== 'replay' || !replayPlaying) return;
    const tickMs = 250;
    const stepMs = replaySpeed * tickMs;
    const id = window.setInterval(() => {
      setReplayClockMs((prev) => {
        if (prev + stepMs >= replayBounds.maxClockMs) {
          setReplayPlaying(false);
          return replayBounds.maxClockMs;
        }
        return prev + stepMs;
      });
    }, tickMs);
    return () => window.clearInterval(id);
  }, [view, replayPlaying, replaySpeed, replayBounds.maxClockMs]);

  useEffect(() => {
    setChartNotice(null);
    setChartFocus(null);
  }, [view, dataMode]);

  // Connected mode live clock + read-only polling with exponential backoff
  const failureCountRef = useRef(0);
  useEffect(() => {
    if (dataMode !== 'connected' || view !== 'terminal') {
      setRemoteDecisions([]);
      setRemoteDisconnected(true);
      setRemoteLastError(null);
      return;
    }
    setRemoteClockMs(Date.now());

    const clockInterval = window.setInterval(() => {
      setRemoteClockMs(Date.now());
    }, 1000);

    if (!bridgeStatus.enabled) {
      setRemoteDisconnected(true);
      setRemoteLastError(bridgeStatus.reason);
      return () => window.clearInterval(clockInterval);
    }

    let cancelled = false;
    let timeoutId: number | null = null;

    const controller = new AbortController();
    const pollOnce = async () => {
      if (cancelled) return;
      if (bridgeStatus.localCollector) {
        const result = await fetchLocalHistory(AbortSignal.any([controller.signal, AbortSignal.timeout(30_000)]));
        if (cancelled) return;
        const rows = result.data?.decisions ?? [];
        setRemoteClockMs(Date.now());
        setRemoteDisconnected(!result.ok);
        setRemoteLastError(result.error);
        setRemoteDecisions(rows);
        setRemoteReceivedUtc({ decision: result.ok ? new Date().toISOString() : null, candles: null, trades: null });
        timeoutId = window.setTimeout(pollOnce, Math.max(5, settings.pollIntervalSeconds) * 1000);
        return;
      }

      const [decRes, candleRes, tradeRes] = await Promise.all([
        fetchRemoteDecision(controller.signal),
        fetchRemoteCandles(90, controller.signal),
        fetchRemoteTrades(undefined, controller.signal),
        fetchRemoteHealth(controller.signal),
      ]);

      if (cancelled) return;

      if (decRes.ok && decRes.data) {
        failureCountRef.current = 0;
        setRemoteDisconnected(false);
        setRemoteLastError(null);
        setRemoteReceivedUtc((prev) => ({ ...prev, decision: decRes.receivedAtUtc }));
        setRemoteDecisions((prev) => {
          const exists = prev.some(
            (d) =>
              d.contract_ticker === decRes.data!.contract_ticker &&
              d.timestamp === decRes.data!.timestamp
          );
          const next = exists ? prev : [...prev, decRes.data!];
          return next.slice(-MAX_BUFFERED_DECISIONS);
        });
      } else {
        failureCountRef.current += 1;
        setRemoteDisconnected(true);
        setRemoteLastError(decRes.error ?? 'Decision bridge unreachable.');
      }

      if (candleRes.ok && candleRes.data && Array.isArray(candleRes.data.candles)) {
        setRemoteFeedErrors((prev) => ({ ...prev, candles: false }));
        setRemoteReceivedUtc((prev) => ({ ...prev, candles: candleRes.receivedAtUtc }));
        setRemoteCandles(candleRes.data.candles.slice(-MAX_BUFFERED_CANDLES));
      } else {
        setRemoteFeedErrors((prev) => ({ ...prev, candles: true }));
      }

      if (tradeRes.ok && tradeRes.data && Array.isArray(tradeRes.data.trades)) {
        setRemoteFeedErrors((prev) => ({ ...prev, trades: false }));
        setRemoteReceivedUtc((prev) => ({ ...prev, trades: tradeRes.receivedAtUtc }));
        setRemoteTrades((prev) =>
          deduplicateTrades([...tradeRes.data!.trades, ...prev]).slice(0, MAX_BUFFERED_TRADES)
        );
      } else {
        setRemoteFeedErrors((prev) => ({ ...prev, trades: true }));
      }

      const nextDelay = computeBackoffMs(settings.pollIntervalSeconds, failureCountRef.current);
      timeoutId = window.setTimeout(pollOnce, nextDelay);
    };

    void pollOnce();

    return () => {
      cancelled = true;
      controller.abort();
      window.clearInterval(clockInterval);
      if (timeoutId !== null) window.clearTimeout(timeoutId);
    };
  }, [dataMode, view, bridgeStatus.enabled, bridgeStatus.reason, bridgeStatus.localCollector, settings.pollIntervalSeconds]);

  const active = remoteDecisions.at(-1);
  const marketTicker = view === 'terminal' && dataMode === 'connected' && bridgeStatus.marketFeeds &&
    active && Date.parse(active.close_time_utc) > remoteClockMs ? active.contract_ticker : null;
  const { market, marketFailed, books } = useLocalMarket(marketTicker, remoteClockMs);
  const [showSettlement, setShowSettlement] = useState(false);

  // --- Unified Normalized Snapshot Derived From Active View & Mode ---
  const snapshot = useMemo(() => {
    // 1. REPLAY VIEW
    if (view === 'replay') {
      const provenance: RecordProvenance = activeReplayBundle.provenance;
      const slice = sliceBundleAtClock(activeReplayBundle, replayClockMs);
      const evaluated = evaluateDecisionReport({
        report: slice.activeReport,
        clockMs: replayClockMs,
        provenance,
        settings,
      });

      const lastCandle = slice.visibleCandles[slice.visibleCandles.length - 1];
      const spotPrice =
        slice.activeReport?.spot_price ??
        (lastCandle && provenance === 'demo' ? Math.round((lastCandle.close + 2.15) * 100) / 100 : null);
      const spotSource =
        slice.activeReport?.spot_source ??
        (provenance === 'demo' ? 'demo_spot_composite' : 'Unavailable');

      const feeds = evaluateFeedHealth({
        clockMs: replayClockMs,
        settings,
        decisionTimestampUtc: slice.activeReport?.timestamp ?? null,
        decisionReceivedUtc: slice.activeReport?.timestamp ?? null,
        decisionSource: slice.activeReport?.settlement_index_source ?? provenance,
        candleTimestampUtc: lastCandle?.time_utc ?? null,
        candleReceivedUtc: lastCandle?.time_utc ?? null,
        candleSource: lastCandle?.source ?? (activeReplayBundle.candlesMode === 'sampled_decisions_only' ? 'None (decision-only import)' : 'Unavailable'),
        candleMissing: slice.visibleCandles.length === 0,
        tradeTimestampUtc: slice.visibleTrades[0]?.timestamp ?? null,
        tradeReceivedUtc: slice.visibleTrades[0]?.timestamp ?? null,
        tradeSource: slice.visibleTrades[0]?.source ?? 'Replay tape',
        connectionOnline: true,
      });

      const decisionHistory = buildContractDecisionHistory({
        reports: slice.visibleDecisions,
        clockMs: replayClockMs,
        provenance,
        settings,
      });

      const performance = computeSessionPerformance({
        provenance,
        decisions: slice.visibleDecisions,
        outcomes: slice.visibleOutcomes,
        clockMs: replayClockMs,
      });

      return {
        provenance,
        clockMs: replayClockMs,
        evaluated,
        spotPrice,
        spotSource,
        candles: slice.visibleCandles,
        candlesMode: activeReplayBundle.candlesMode,
        sampledDecisionPoints: slice.sampledDecisionPoints,
        trades: slice.visibleTrades,
        books: slice.books,
        levels: slice.visibleLevels,
        decisionHistory,
        allVisibleDecisions: slice.visibleDecisions,
        feeds,
        healthSummary: summarizeConnectionHealth(feeds),
        performance,
        sessionLabel: activeReplayBundle.label,
      };
    }

    // 2. TERMINAL VIEW — CONNECTED READ-ONLY MODE
    if (dataMode === 'connected') {
      const provenance: RecordProvenance = 'connected';
      const local = bridgeStatus.localCollector;
      const reports = local ? remoteDecisions.filter(row =>
        Date.parse(row.timestamp) <= remoteClockMs && remoteClockMs < Date.parse(row.close_time_utc)
      ) : remoteDecisions;
      const latestReport =
        reports.length > 0 ? reports[reports.length - 1] : null;
      const evaluated = evaluateDecisionReport({
        report: latestReport,
        clockMs: remoteClockMs,
        provenance,
        settings,
        disconnected: remoteDisconnected,
      });

      const candles = local ? market?.candles ?? [] : remoteCandles;
      const trades = local ? deduplicateTrades([...(market?.contracts ?? []), ...(market?.spot ?? [])]) : remoteTrades;
      const spot = market?.spot?.[0];
      const spotFresh = spot && remoteClockMs - Date.parse(spot.timestamp) <= 30_000;
      const received = market ? new Date(market.receivedAt).toISOString() : null;
      const lastCandle = candles[candles.length - 1];
      const levels = computeDynamicLevels({
        candles,
        clockMs: remoteClockMs,
        engineLevels: latestReport?.engine_levels,
      });

      const feeds = evaluateFeedHealth({
        clockMs: remoteClockMs,
        settings,
        decisionTimestampUtc: latestReport?.timestamp ?? null,
        decisionReceivedUtc: remoteReceivedUtc.decision,
        decisionSource: latestReport?.settlement_index_source ?? 'bridge',
        decisionDisconnected: remoteDisconnected,
        candleTimestampUtc: local && lastCandle ? new Date((lastCandle.time_sec + 60) * 1000).toISOString() : lastCandle?.time_utc ?? null,
        candleReceivedUtc: received ?? remoteReceivedUtc.candles,
        candleSource: lastCandle?.source ?? (local ? 'Unavailable' : 'bridge'),
        candleMissing: candles.length === 0 || remoteFeedErrors.candles,
        tradeTimestampUtc: trades[0]?.timestamp ?? null,
        tradeReceivedUtc: received ?? remoteReceivedUtc.trades,
        tradeSource: local ? 'Kalshi / Coinbase' : trades[0]?.source ?? 'bridge',
        tradeFeedError: remoteFeedErrors.trades,
        connectionOnline: !remoteDisconnected && bridgeStatus.enabled,
      });

      if (local) {
        const tape = feeds.find(feed => feed.feed === 'trades')!;
        if (!market?.contracts || !market.spot) {
          tape.status = market?.contracts || market?.spot ? 'degraded' : 'unavailable';
          tape.detail = !market ? 'No current market snapshot.' :
            [!market.contracts && 'Kalshi', !market.spot && 'Coinbase'].filter(Boolean).join(' and ') + ' tape unavailable.';
        }
      }

      const sampled = local && (showSettlement || !candles.length || feeds.find(f => f.feed === 'candles')?.status === 'stale');
      const decisionHistory = buildContractDecisionHistory({
        reports,
        clockMs: remoteClockMs,
        provenance,
        settings,
      });

      const performance = computeSessionPerformance({
        provenance,
        decisions: reports,
        outcomes: [],
        clockMs: remoteClockMs,
      });

      return {
        provenance,
        clockMs: remoteClockMs,
        evaluated,
        spotPrice: spotFresh ? spot.price : latestReport?.spot_price ?? null,
        spotSource: spotFresh ? 'Coinbase' : latestReport?.spot_source ?? 'Unavailable',
        candles,
        candlesMode: sampled ? 'sampled_decisions_only' as const : 'ohlcv' as const,
        sampledDecisionPoints: local ? reports.flatMap(row => row.settlement_index === null ? [] : [{
          time_sec: Math.floor(Date.parse(row.timestamp) / 1000),
          value: row.settlement_index,
          timestamp: row.timestamp,
        }]) : [],
        trades,
        books: local ? visibleBooks(books, latestReport, remoteClockMs) : [],
        levels: sampled ? [] : levels,
        decisionHistory,
        allVisibleDecisions: reports,
        feeds,
        healthSummary: local && feeds[0].status === 'healthy'
          ? { status: 'healthy' as const, label: 'Decision current' }
          : summarizeConnectionHealth(feeds),
        performance,
        sessionLabel: local ? 'Local KXBTC15M monitor' : bridgeStatus.enabled
          ? `Connected Bridge (${bridgeStatus.configuredOriginHost})`
          : 'Connected Mode (Not Configured)',
      };
    }

    // 3. TERMINAL VIEW — DEMO MODE (DEFAULT)
    const provenance: RecordProvenance = 'demo';
    const { activeReport, activeSpotPrice, activeSpotSource } = resolveDemoActiveReport({
      bundle: demoData.bundle,
      clockMs: demoClockMs,
      scenario: demoScenario,
    });

    const slice = sliceBundleAtClock(demoData.bundle, demoClockMs);
    const evaluated = evaluateDecisionReport({
      report: activeReport,
      clockMs: demoClockMs,
      provenance,
      settings,
    });

    const lastCandle = slice.visibleCandles[slice.visibleCandles.length - 1];
    const feeds = evaluateFeedHealth({
      clockMs: demoClockMs,
      settings,
      decisionTimestampUtc: activeReport?.timestamp ?? null,
      decisionReceivedUtc: new Date(demoClockMs).toISOString(),
      decisionSource: activeReport?.settlement_index_source ?? 'fixture',
      candleTimestampUtc: lastCandle?.time_utc ?? null,
      candleReceivedUtc: new Date(demoClockMs).toISOString(),
      candleSource: lastCandle?.source ?? 'demo_ohlcv_synth',
      tradeTimestampUtc: slice.visibleTrades[0]?.timestamp ?? null,
      tradeReceivedUtc: new Date(demoClockMs).toISOString(),
      tradeSource: 'demo_trade_tape',
      connectionOnline: true,
    });

    // Include active scenario override in history list if activeReport exists
    const historyReports = activeReport
      ? [
          ...slice.visibleDecisions.filter(
            (d) =>
              !(
                d.contract_ticker === activeReport.contract_ticker &&
                d.timestamp === activeReport.timestamp
              )
          ),
          activeReport,
        ]
      : slice.visibleDecisions;

    const decisionHistory = buildContractDecisionHistory({
      reports: historyReports,
      clockMs: demoClockMs,
      provenance,
      settings,
    });

    const performance = computeSessionPerformance({
      provenance,
      decisions: slice.visibleDecisions,
      outcomes: slice.visibleOutcomes,
      clockMs: demoClockMs,
    });

    return {
      provenance,
      clockMs: demoClockMs,
      evaluated,
      spotPrice: activeSpotPrice,
      spotSource: activeSpotSource,
      candles: slice.visibleCandles,
      candlesMode: 'ohlcv' as const,
      sampledDecisionPoints: slice.sampledDecisionPoints,
      trades: slice.visibleTrades,
      books: [],
      levels: slice.visibleLevels,
      decisionHistory,
      allVisibleDecisions: historyReports,
      feeds,
      healthSummary: summarizeConnectionHealth(feeds),
      performance,
      sessionLabel: demoData.bundle.label,
    };
  }, [
    view,
    dataMode,
    demoData.bundle,
    demoClockMs,
    demoScenario,
    activeReplayBundle,
    replayClockMs,
    settings,
    remoteDecisions,
    market,
    books,
    showSettlement,
    remoteCandles,
    remoteTrades,
    remoteClockMs,
    remoteDisconnected,
    remoteReceivedUtc,
    remoteFeedErrors,
    bridgeStatus,
  ]);

  // --- Actions ---
  const selectDemoScenario = useCallback(
    (scenario: DemoScenarioId) => {
      setDataMode('demo');
      setView('terminal');
      setDemoScenario(scenario);
      setDemoClockMs(demoData.scenarioClocks[scenario]);
      setDemoPlaying(scenario === 'rollover');
      setChartNotice(null);
    },
    [demoData.scenarioClocks]
  );

  const restoreDemoFeed = useCallback(() => {
    setDemoScenario('illustrative_yes');
    setDemoClockMs(demoData.scenarioClocks.illustrative_yes);
    setDemoPlaying(false);
    setChartNotice('Demo feed restored to fresh source timestamp.');
  }, [demoData.scenarioClocks]);

  const restartDemo = useCallback(() => {
    setDemoScenario('no_trade');
    setDemoClockMs(OPENING_CLOCK_MS);
    setDemoPlaying(false);
    setChartNotice(null);
  }, []);

  const stepDemoSeconds = useCallback((deltaSec: number) => {
    setDemoClockMs((prev) => {
      const min = Date.parse('2026-12-09T14:00:00Z');
      const max = Date.parse('2026-12-09T14:46:00Z');
      return Math.max(min, Math.min(max, prev + deltaSec * 1000));
    });
  }, []);

  const stepReplaySeconds = useCallback(
    (deltaSec: number) => {
      setReplayClockMs((prev) =>
        Math.max(replayBounds.minClockMs, Math.min(replayBounds.maxClockMs, prev + deltaSec * 1000))
      );
    },
    [replayBounds.minClockMs, replayBounds.maxClockMs]
  );

  const jumpReplayToWindow = useCallback(
    (ticker: string) => {
      const win = replayWindows.find((w) => w.contract_ticker === ticker);
      if (!win) return;
      setReplayPlaying(false);
      setReplayClockMs(win.firstDecisionMs);
      setChartNotice(`Jumped replay to ${ticker} first decision.`);
    },
    [replayWindows]
  );

  const jumpReplayToNextDecision = useCallback(() => {
    const next = activeReplayBundle.decisions.find((d) => {
      const ms = parseUtcMs(d.timestamp);
      return ms !== null && ms > replayClockMs;
    });
    if (next) {
      const ms = parseUtcMs(next.timestamp)!;
      setReplayPlaying(false);
      setReplayClockMs(ms);
      setChartNotice(`Jumped to decision at ${next.timestamp.slice(11, 19)} UTC.`);
    } else if (activeReplayBundle.decisions.length > 0) {
      const first = activeReplayBundle.decisions[0];
      const ms = parseUtcMs(first.timestamp)!;
      setReplayPlaying(false);
      setReplayClockMs(ms);
      setChartNotice('Wrapped to first decision in bundle.');
    }
  }, [activeReplayBundle.decisions, replayClockMs]);

  const importLocalFile = useCallback((fileName: string, content: string, byteLength?: number) => {
    const result = parseImportedContent({ fileName, content, byteLength });
    setImportStatus(result);
    if (result.bundle) {
      setImportedBundle(result.bundle);
      setView('replay');
      setReplayPlaying(false);
      const lastDecisionMs = Date.parse(result.bundle.decisions.at(-1)!.timestamp);
      setReplayClockMs(Math.max(lastDecisionMs, result.bundle.books?.at(-1)?.receivedAt ?? 0));
      setChartNotice(
        `Loaded local import "${result.bundle.label}" (${result.acceptedDecisions} decision rows, isolated from Demo).`
      );
    }
    return result;
  }, []);

  const clearImportedBundle = useCallback(() => {
    setImportedBundle(null);
    setImportStatus(null);
    setReplayPlaying(false);
    setReplayClockMs(OPENING_CLOCK_MS);
    setChartNotice('Cleared local import; Replay is now using the deterministic Demo bundle.');
  }, []);

  const exportCurrentWindowJson = useCallback(() => {
    const artifact = buildWindowExportArtifact({
      provenance: snapshot.provenance,
      view,
      label: snapshot.sessionLabel,
      clockMs: snapshot.clockMs,
      evaluated: snapshot.evaluated,
      allDecisions: snapshot.allVisibleDecisions,
      allCandles: snapshot.candles,
      allTrades: snapshot.trades,
      allBooks: snapshot.books,
    });
    const json = JSON.stringify(artifact, null, 2);
    const blob = new Blob([json], { type: 'application/json' });
    const url = URL.createObjectURL(blob);
    const a = document.createElement('a');
    a.href = url;
    a.download = `${artifact.contract_ticker}-${artifact.clock_utc.replace(/[:.]/g, '-')}.json`;
    document.body.appendChild(a);
    a.click();
    document.body.removeChild(a);
    URL.revokeObjectURL(url);
    setChartNotice(`Exported ${artifact.contract_ticker} snapshot (btc15.window_export.v1).`);
    return artifact;
  }, [snapshot, view]);

  const locateTimestampOnChart = useCallback(
    (isoOrSec: string | number, label: string) => {
      const targetSec =
        typeof isoOrSec === 'number'
          ? isoOrSec
          : Math.floor((parseUtcMs(isoOrSec) ?? NaN) / 1000);
      if (!Number.isFinite(targetSec)) {
        setChartNotice(`Cannot locate "${label}" — timestamp is missing or invalid.`);
        return;
      }

      const times =
        snapshot.candlesMode === 'ohlcv'
          ? snapshot.candles.map((c) => c.time_sec)
          : snapshot.sampledDecisionPoints.map((p) => p.time_sec);

      if (times.length === 0) {
        setChartNotice(`Chart has no plotted bars/points yet to locate "${label}".`);
        return;
      }

      const minSec = times[0];
      const maxSec = times[times.length - 1] + 60;
      if (targetSec < minSec || targetSec > maxSec) {
        setChartNotice(
          `"${label}" (${new Date(targetSec * 1000).toISOString().slice(11, 19)} UTC) is outside the currently plotted chart range.`
        );
        return;
      }

      setChartFocus({ timeSec: targetSec, nonce: Date.now(), label });
      setChartNotice(`Located ${label} at ${new Date(targetSec * 1000).toISOString().slice(11, 19)} UTC on chart.`);
    },
    [snapshot.candles, snapshot.candlesMode, snapshot.sampledDecisionPoints]
  );

  return {
    view,
    setView,
    dataMode,
    setDataMode,
    settings,
    setSettings,
    demoScenario,
    demoPlaying,
    setDemoPlaying,
    selectDemoScenario,
    restoreDemoFeed,
    restartDemo,
    stepDemoSeconds,
    // Replay
    activeReplayBundle,
    importedBundle,
    importStatus,
    replayClockMs,
    setReplayClockMs,
    replayPlaying,
    setReplayPlaying,
    replaySpeed,
    setReplaySpeed,
    replayBounds,
    replayWindows,
    stepReplaySeconds,
    jumpReplayToWindow,
    jumpReplayToNextDecision,
    importLocalFile,
    clearImportedBundle,
    market,
    marketFailed,
    setShowSettlement,
    // Remote / Connected
    bridgeStatus,
    ready,
    remoteLastError,
    // Snapshot
    snapshot,
    // Modals & chart focus
    evidenceModalOpen,
    setEvidenceModalOpen,
    settingsModalOpen,
    setSettingsModalOpen,
    chartFocus,
    chartNotice,
    setChartNotice,
    locateTimestampOnChart,
    exportCurrentWindowJson,
  };
}
