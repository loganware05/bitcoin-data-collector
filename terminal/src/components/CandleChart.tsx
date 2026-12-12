import { useCallback, useEffect, useMemo, useRef, useState } from 'react';
import {
  CandlestickSeries,
  ColorType,
  CrosshairMode,
  HistogramSeries,
  LineSeries,
  LineStyle,
  createChart,
  createSeriesMarkers,
  type AutoscaleInfo,
  type IChartApi,
  type IPriceLine,
  type ISeriesApi,
  type ISeriesMarkersPluginApi,
  type SeriesMarker,
  type Time,
  type UTCTimestamp,
} from 'lightweight-charts';
import {
  FastForward,
  Layers,
  Lock,
  Pause,
  Play,
  RotateCcw,
  Scan,
  Unlock,
} from 'lucide-react';
import { FIFTEEN_MINUTES_SEC, parseUtcMs } from '../domain/clock';
import { formatUsd, formatUtcTime } from '../domain/format';
import type {
  Candle,
  DemoScenarioId,
  DynamicLevel,
  EvaluatedDecision,
  RecordProvenance,
  TradeRecord,
} from '../domain/types';
import type { ChartFocusRequest } from '../state/useTerminalStore';

interface CandleChartProps {
  candles: Candle[];
  candlesMode: 'ohlcv' | 'sampled_decisions_only';
  sampledDecisionPoints: Array<{ time_sec: number; value: number; timestamp: string }>;
  evaluated: EvaluatedDecision;
  levels: DynamicLevel[];
  trades: TradeRecord[];
  clockMs: number;
  provenance: RecordProvenance;
  showDemoControls: boolean;
  demoScenario: DemoScenarioId;
  demoPlaying: boolean;
  onToggleDemoPlay: () => void;
  onRestartDemo: () => void;
  onStepDemoSeconds: (delta: number) => void;
  onSelectDemoScenario: (scenario: DemoScenarioId) => void;
  chartFocus: ChartFocusRequest | null;
  chartNotice: string | null;
  onClearNotice: () => void;
}

interface OverlayGeometry {
  width: number;
  height: number;
  activeWindowRect: { x1: number; x2: number } | null;
  dividers: Array<{ x: number; label: string }>;
  levelLines: Array<{
    id: string;
    x1: number;
    y: number;
    label: string;
    price: number;
    origin: DynamicLevel['origin'];
    kind: DynamicLevel['kind'];
  }>;
}

interface InspectedBar {
  timeSec: number;
  open: number;
  high: number;
  low: number;
  close: number;
  volume: number | null;
}

const SCENARIO_OPTIONS: Array<{ id: DemoScenarioId; label: string }> = [
  { id: 'no_trade', label: 'NO TRADE (Fixture)' },
  { id: 'illustrative_yes', label: 'Illustrative YES' },
  { id: 'illustrative_no', label: 'Illustrative NO' },
  { id: 'stale_feed', label: 'Stale feed' },
  { id: 'missing_reference', label: 'Missing ref' },
  { id: 'rollover', label: 'Rollover' },
];

export function CandleChart({
  candles,
  candlesMode,
  sampledDecisionPoints,
  evaluated,
  levels,
  trades,
  clockMs,
  provenance,
  showDemoControls,
  demoScenario,
  demoPlaying,
  onToggleDemoPlay,
  onRestartDemo,
  onStepDemoSeconds,
  onSelectDemoScenario,
  chartFocus,
  chartNotice,
  onClearNotice,
}: CandleChartProps) {
  const containerRef = useRef<HTMLDivElement | null>(null);
  const chartRef = useRef<IChartApi | null>(null);
  const candleSeriesRef = useRef<ISeriesApi<'Candlestick'> | null>(null);
  const volumeSeriesRef = useRef<ISeriesApi<'Histogram'> | null>(null);
  const sampledLineRef = useRef<ISeriesApi<'Line'> | null>(null);
  const markersPluginRef = useRef<ISeriesMarkersPluginApi<Time> | null>(null);
  const targetPriceLineRef = useRef<IPriceLine | null>(null);
  const refPriceLineRef = useRef<IPriceLine | null>(null);

  const [showLevels, setShowLevels] = useState(provenance !== 'connected');
  const [showVolume, setShowVolume] = useState(true);
  const [showWindowShade, setShowWindowShade] = useState(true);
  const [showTradeMarkers, setShowTradeMarkers] = useState(provenance !== 'connected');
  const [followLatest, setFollowLatest] = useState(true);
  const followRef = useRef(followLatest);
  followRef.current = followLatest;
  const [inspectedBar, setInspectedBar] = useState<InspectedBar | null>(null);
  const [overlayGeom, setOverlayGeom] = useState<OverlayGeometry>({
    width: 0,
    height: 0,
    activeWindowRect: null,
    dividers: [],
    levelLines: [],
  });

  // Refs for latest props inside stable chart event callbacks (avoiding chart rebuilds)
  const candlesByTimeRef = useRef<Map<number, Candle>>(new Map());
  const latestOverlayInputsRef = useRef({
    candles,
    levels,
    evaluated,
    clockMs,
    candlesMode,
  });

  useEffect(() => {
    latestOverlayInputsRef.current = { candles, levels, evaluated, clockMs, candlesMode };
    const map = new Map<number, Candle>();
    for (const c of candles) map.set(c.time_sec, c);
    candlesByTimeRef.current = map;
  }, [candles, levels, evaluated, clockMs, candlesMode]);

  const recomputeOverlay = useCallback(() => {
    const chart = chartRef.current;
    const el = containerRef.current;
    const priceSeries =
      latestOverlayInputsRef.current.candlesMode === 'ohlcv'
        ? candleSeriesRef.current
        : sampledLineRef.current;
    if (!chart || !el || !priceSeries) return;

    const width = el.clientWidth;
    const height = el.clientHeight;
    if (width <= 0 || height <= 0) return;

    const ts = chart.timeScale();
    const { candles: curCandles, levels: curLevels, evaluated: curEval } =
      latestOverlayInputsRef.current;

    // 1. Active 15-minute window shading
    let activeWindowRect: { x1: number; x2: number } | null = null;
    const openMs = parseUtcMs(curEval.raw?.open_time_utc);
    const closeMs = parseUtcMs(curEval.raw?.close_time_utc);
    if (openMs !== null && closeMs !== null) {
      const openSec = Math.floor(openMs / 1000) as UTCTimestamp;
      const closeSec = Math.floor(closeMs / 1000) as UTCTimestamp;
      const xStart = ts.timeToCoordinate(openSec);
      const xEnd = ts.timeToCoordinate(closeSec);
      if (xStart !== null || xEnd !== null) {
        const left = xStart !== null ? Math.max(0, xStart) : 0;
        const right = xEnd !== null ? Math.min(width - 68, xEnd) : width - 68;
        if (right > left) {
          activeWindowRect = { x1: left, x2: right };
        }
      }
    }

    // 2. 15-minute boundary vertical dividers across plotted candle range
    const dividers: Array<{ x: number; label: string }> = [];
    if (curCandles.length > 0) {
      const minSec = curCandles[0].time_sec;
      const maxSec = curCandles[curCandles.length - 1].time_sec;
      const firstBoundary = Math.ceil(minSec / FIFTEEN_MINUTES_SEC) * FIFTEEN_MINUTES_SEC;
      for (let t = firstBoundary; t <= maxSec + FIFTEEN_MINUTES_SEC; t += FIFTEEN_MINUTES_SEC) {
        const x = ts.timeToCoordinate(t as UTCTimestamp);
        if (x !== null && x > 8 && x < width - 72) {
          const d = new Date(t * 1000);
          const hh = String(d.getUTCHours()).padStart(2, '0');
          const mm = String(d.getUTCMinutes()).padStart(2, '0');
          dividers.push({ x, label: `${hh}:${mm}` });
        }
      }
    }

    // 3. Confirmed dynamic levels (drawn strictly from confirmation time onward)
    const levelLines: OverlayGeometry['levelLines'] = [];
    for (const lvl of curLevels) {
      const y = priceSeries.priceToCoordinate(lvl.price);
      if (y === null || y < 10 || y > height - 30) continue;
      // Find coordinate at confirmedTimeSec (clamping to nearest plotted bar >= confirmedTimeSec if exact bar missing)
      let x1 = ts.timeToCoordinate(lvl.confirmedTimeSec as UTCTimestamp);
      if (x1 === null && curCandles.length > 0) {
        const nearest = curCandles.find((c) => c.time_sec >= lvl.confirmedTimeSec);
        if (nearest) {
          x1 = ts.timeToCoordinate(nearest.time_sec as UTCTimestamp);
        }
      }
      if (x1 === null) continue;
      const clampedX1 = Math.max(0, Math.min(width - 75, x1));
      levelLines.push({
        id: lvl.id,
        x1: clampedX1,
        y,
        label: lvl.origin === 'engine' ? lvl.label : lvl.kind === 'swing_high' ? 'Swing H (2-bar)' : 'Swing L (2-bar)',
        price: lvl.price,
        origin: lvl.origin,
        kind: lvl.kind,
      });
    }

    setOverlayGeom({
      width,
      height,
      activeWindowRect,
      dividers,
      levelLines,
    });
  }, []);

  // Mount Lightweight Charts ONCE on initial render
  useEffect(() => {
    const container = containerRef.current;
    if (!container) return;

    const chart = createChart(container, {
      width: container.clientWidth || 800,
      height: container.clientHeight || 420,
      layout: {
        background: { type: ColorType.Solid, color: '#0D131B' },
        textColor: '#98A9BC',
        fontFamily: '"IBM Plex Mono", ui-monospace, monospace',
        fontSize: 11,
        attributionLogo: false,
      },
      grid: {
        vertLines: { color: '#15202D' },
        horzLines: { color: '#15202D' },
      },
      crosshair: {
        mode: CrosshairMode.Normal,
        vertLine: {
          color: '#3B82F6',
          width: 1,
          style: LineStyle.Dashed,
          labelBackgroundColor: '#1D2B3B',
        },
        horzLine: {
          color: '#3B82F6',
          width: 1,
          style: LineStyle.Dashed,
          labelBackgroundColor: '#1D2B3B',
        },
      },
      rightPriceScale: {
        borderColor: '#1F2D3D',
        scaleMargins: { top: 0.1, bottom: 0.22 },
      },
      timeScale: {
        borderColor: '#1F2D3D',
        timeVisible: true,
        secondsVisible: false,
        rightOffset: 9,
        barSpacing: 11,
      },
      handleScroll: { mouseWheel: true, pressedMouseMove: true, horzTouchDrag: true },
      handleScale: { axisPressedMouseMove: true, mouseWheel: true, pinch: true },
    });

    const candleSeries = chart.addSeries(CandlestickSeries, {
      upColor: '#14B8A6',
      downColor: '#F06464',
      borderUpColor: '#14B8A6',
      borderDownColor: '#F06464',
      wickUpColor: '#14B8A6',
      wickDownColor: '#F06464',
      priceFormat: { type: 'price', precision: 2, minMove: 0.01 },
    });

    const volumeSeries = chart.addSeries(HistogramSeries, {
      priceFormat: { type: 'volume' },
      priceScaleId: 'volume',
      lastValueVisible: false,
      priceLineVisible: false,
    });
    chart.priceScale('volume').applyOptions({
      scaleMargins: { top: 0.82, bottom: 0 },
    });

    const sampledLine = chart.addSeries(LineSeries, {
      color: '#60A5FA',
      lineWidth: 2,
      lineVisible: false,
      lastValueVisible: false,
      priceLineVisible: false,
      autoscaleInfoProvider: (original: () => AutoscaleInfo | null) => {
        const info = original();
        const target = latestOverlayInputsRef.current.evaluated.raw?.target_price;
        if (info?.priceRange && target != null) {
          info.priceRange.minValue = Math.min(info.priceRange.minValue, target);
          info.priceRange.maxValue = Math.max(info.priceRange.maxValue, target);
        }
        return info;
      },
      pointMarkersVisible: true,
      pointMarkersRadius: 4,
      crosshairMarkerVisible: true,
      visible: false,
      priceFormat: { type: 'price', precision: 2, minMove: 0.01 },
    });

    const markersPlugin = createSeriesMarkers(candleSeries, []);

    chartRef.current = chart;
    candleSeriesRef.current = candleSeries;
    volumeSeriesRef.current = volumeSeries;
    sampledLineRef.current = sampledLine;
    markersPluginRef.current = markersPlugin;

    const handleCrosshairMove = (param: { time?: Time }) => {
      if (!param.time || typeof param.time !== 'number') {
        setInspectedBar(null);
        return;
      }
      const bar = candlesByTimeRef.current.get(param.time);
      if (bar) {
        setInspectedBar({
          timeSec: bar.time_sec,
          open: bar.open,
          high: bar.high,
          low: bar.low,
          close: bar.close,
          volume: bar.volume,
        });
      } else {
        setInspectedBar(null);
      }
    };

    chart.subscribeCrosshairMove(handleCrosshairMove);
    chart.timeScale().subscribeVisibleLogicalRangeChange(recomputeOverlay);

    const resizeObserver = new ResizeObserver((entries) => {
      for (const entry of entries) {
        const { width, height } = entry.contentRect;
        if (width > 0 && height > 0) {
          chart.applyOptions({ width: Math.floor(width), height: Math.floor(height) });
          if (followRef.current && latestOverlayInputsRef.current.candlesMode === 'sampled_decisions_only') {
            chart.timeScale().fitContent();
          }
          recomputeOverlay();
        }
      }
    });
    resizeObserver.observe(container);

    return () => {
      resizeObserver.disconnect();
      chart.unsubscribeCrosshairMove(handleCrosshairMove);
      chart.timeScale().unsubscribeVisibleLogicalRangeChange(recomputeOverlay);
      chart.remove();
      chartRef.current = null;
      candleSeriesRef.current = null;
      volumeSeriesRef.current = null;
      sampledLineRef.current = null;
      markersPluginRef.current = null;
      targetPriceLineRef.current = null;
      refPriceLineRef.current = null;
    };
  }, [recomputeOverlay]);

  // Update candle / sampled-line data incrementally without rebuilding chart
  useEffect(() => {
    const chart = chartRef.current;
    const candleSeries = candleSeriesRef.current;
    const volumeSeries = volumeSeriesRef.current;
    const sampledLine = sampledLineRef.current;
    if (!chart || !candleSeries || !volumeSeries || !sampledLine) return;

    if (candlesMode === 'ohlcv') {
      candleSeries.applyOptions({ visible: true });
      volumeSeries.applyOptions({ visible: showVolume });
      sampledLine.applyOptions({ visible: false });

      candleSeries.setData(
        candles.map((c) => ({
          time: c.time_sec as UTCTimestamp,
          open: c.open,
          high: c.high,
          low: c.low,
          close: c.close,
        }))
      );

      volumeSeries.setData(
        candles.map((c) => ({
          time: c.time_sec as UTCTimestamp,
          value: c.volume,
          color: c.close >= c.open ? 'rgba(20, 184, 166, 0.28)' : 'rgba(240, 100, 100, 0.28)',
        }))
      );

      // Show ~45 minutes initially when followLatest is enabled
      if (followLatest && candles.length > 0) {
        const lastSec = candles[candles.length - 1].time_sec;
        const fromSec = Math.max(candles[0].time_sec, lastSec - 45 * 60);
        const toSec = lastSec + 4 * 60;
        chart.timeScale().setVisibleRange({
          from: fromSec as UTCTimestamp,
          to: toSec as UTCTimestamp,
        });
      }
    } else {
      candleSeries.applyOptions({ visible: false });
      volumeSeries.applyOptions({ visible: false });
      candleSeries.setData([]);
      volumeSeries.setData([]);
      sampledLine.applyOptions({ visible: true });

      const dedupPoints = new Map<number, number>();
      for (const pt of sampledDecisionPoints) {
        dedupPoints.set(pt.time_sec, pt.value);
      }
      const sortedPts = Array.from(dedupPoints.entries())
        .sort((a, b) => a[0] - b[0])
        .map(([time, value]) => ({ time: time as UTCTimestamp, value }));

      const points: { time: UTCTimestamp; value?: number }[] = [];
      for (const point of sortedPts) {
        const previous = points.at(-1);
        if (previous && point.time - previous.time > 30) {
          // Whitespace preserves missing samples without inventing a price.
          const blanks = Math.min(60, Math.floor((point.time - previous.time) / 15) - 1);
          for (let i = 1; i <= blanks; i++) {
            points.push({ time: (previous.time + 15 * i) as UTCTimestamp });
          }
        }
        points.push(point);
      }
      sampledLine.setData(points);
      if (followLatest && sortedPts.length > 0) {
        chart.timeScale().fitContent();
      }
    }

    recomputeOverlay();
  }, [candles, candlesMode, sampledDecisionPoints, showVolume, followLatest, recomputeOverlay]);

  // Update Target Price (amber dashed) and Settlement Reference (blue solid) lines
  useEffect(() => {
    const primarySeries =
      candlesMode === 'ohlcv' ? candleSeriesRef.current : sampledLineRef.current;
    const otherSeries =
      candlesMode === 'ohlcv' ? sampledLineRef.current : candleSeriesRef.current;
    if (!primarySeries || !otherSeries) return;

    if (targetPriceLineRef.current) {
      try {
        primarySeries.removePriceLine(targetPriceLineRef.current);
      } catch {
        // Ignore if removed from other series
      }
      try {
        otherSeries.removePriceLine(targetPriceLineRef.current);
      } catch {
        // Ignore
      }
      targetPriceLineRef.current = null;
    }

    if (refPriceLineRef.current) {
      try {
        primarySeries.removePriceLine(refPriceLineRef.current);
      } catch {
        // Ignore
      }
      try {
        otherSeries.removePriceLine(refPriceLineRef.current);
      } catch {
        // Ignore
      }
      refPriceLineRef.current = null;
    }

    const target = evaluated.raw?.target_price;
    if (typeof target === 'number' && Number.isFinite(target)) {
      targetPriceLineRef.current = primarySeries.createPriceLine({
        price: target,
        color: '#F59E0B',
        lineWidth: 2,
        lineStyle: LineStyle.Dashed,
        axisLabelVisible: true,
        title: 'TARGET',
      });
    }

    const refPrice = evaluated.raw?.settlement_index;
    if (typeof refPrice === 'number' && Number.isFinite(refPrice)) {
      refPriceLineRef.current = primarySeries.createPriceLine({
        price: refPrice,
        color: '#3B82F6',
        lineWidth: 1,
        lineStyle: LineStyle.Solid,
        axisLabelVisible: true,
        title: 'REF',
      });
    }

    recomputeOverlay();
  }, [evaluated.raw?.target_price, evaluated.raw?.settlement_index, candlesMode, recomputeOverlay]);

  // Update trade markers on candles (Kalshi active-contract large prints only)
  useEffect(() => {
    const plugin = markersPluginRef.current;
    if (!plugin) return;

    if (!showTradeMarkers || candlesMode !== 'ohlcv' || candles.length === 0) {
      plugin.setMarkers([]);
      return;
    }

    const activeTicker = evaluated.raw?.contract_ticker;
    const candleSet = new Set(candles.map((c) => c.time_sec));
    const kalshiTrades = trades
      .filter((t) => t.venue_kind === 'kalshi_contract')
      .filter((t) => (!activeTicker ? true : t.contract_ticker === activeTicker))
      .sort((a, b) => a.time_sec - b.time_sec);

    // Bound marker density to one total per taker side per completed minute.
    const totals = new Map<string, { time: number; side: string; size: number }>();
    for (const t of kalshiTrades) {
      const snappedBar = Math.floor(t.time_sec / 60) * 60;
      if (!candleSet.has(snappedBar)) continue;
      const key = snappedBar + ':' + t.side;
      const total = totals.get(key) ?? { time: snappedBar, side: t.side, size: 0 };
      total.size += t.quantity;
      totals.set(key, total);
    }
    const markers: SeriesMarker<Time>[] = [];
    for (const t of totals.values()) {
      markers.push({
        time: t.time as UTCTimestamp,
        position: t.side === 'NO' ? 'aboveBar' : 'belowBar',
        color: t.side === 'YES' ? '#14B8A6' : t.side === 'NO' ? '#F06464' : '#98A9BC',
        shape: t.side === 'YES' ? 'arrowUp' : t.side === 'NO' ? 'arrowDown' : 'circle',
        text: `${t.side === 'YES' ? 'Y' : t.side === 'NO' ? 'N' : '?'} ${Number(t.size.toFixed(2))}`,
      });
    }

    plugin.setMarkers(markers);
  }, [trades, showTradeMarkers, candlesMode, candles, evaluated.raw?.contract_ticker]);

  // Recompute overlay when levels change
  useEffect(() => {
    recomputeOverlay();
  }, [levels, showLevels, showWindowShade, recomputeOverlay]);

  // Handle focus requests from lower evidence panel row clicks
  useEffect(() => {
    if (!chartFocus || !chartRef.current) return;
    setFollowLatest(false);
    const fromSec = chartFocus.timeSec - 15 * 60;
    const toSec = chartFocus.timeSec + 15 * 60;
    try {
      chartRef.current.timeScale().setVisibleRange({
        from: fromSec as UTCTimestamp,
        to: toSec as UTCTimestamp,
      });
      recomputeOverlay();
    } catch {
      chartRef.current.timeScale().fitContent();
    }
  }, [chartFocus, recomputeOverlay]);

  const handleResetView = useCallback(() => {
    setFollowLatest(true);
    if (!chartRef.current) return;
    if (candlesMode === 'ohlcv' && candles.length > 0) {
      const lastSec = candles[candles.length - 1].time_sec;
      const fromSec = Math.max(candles[0].time_sec, lastSec - 45 * 60);
      chartRef.current.timeScale().setVisibleRange({
        from: fromSec as UTCTimestamp,
        to: (lastSec + 4 * 60) as UTCTimestamp,
      });
    } else {
      chartRef.current.timeScale().fitContent();
    }
    recomputeOverlay();
  }, [candles, candlesMode, recomputeOverlay]);

  const latestBar = useMemo(() => {
    if (candles.length === 0) return null;
    const last = candles[candles.length - 1];
    return {
      timeSec: last.time_sec,
      open: last.open,
      high: last.high,
      low: last.low,
      close: last.close,
      volume: last.volume,
    };
  }, [candles]);

  const activeReadout = inspectedBar ?? latestBar;
  const isHoveringHistory =
    inspectedBar !== null && latestBar !== null && inspectedBar.timeSec !== latestBar.timeSec;

  return (
    <section
      aria-label={candlesMode === 'ohlcv' ? '1-minute BTC candlestick chart' : 'Sampled settlement reference'}
      className="h-full bg-[#111923] border border-[#1F2D3D] rounded flex flex-col overflow-hidden"
    >
      {/* Top Toolbar: OHLC Readout (distinguishing inspected history vs current) + Overlays + View */}
      <div className="px-3 py-2 border-b border-[#182330] flex flex-wrap items-center justify-between gap-2 text-xs">
        <div className="flex flex-wrap items-center gap-x-3 gap-y-1 min-w-0">
          {activeReadout ? (
            <>
              <span
                className={`font-mono-tabular font-semibold px-1.5 py-0.5 rounded-sm text-[10.5px] whitespace-nowrap ${
                  isHoveringHistory
                    ? 'bg-[#3B82F6]/20 text-[#93C5FD] border border-[#3B82F6]/40'
                    : 'bg-[#16202C] text-[#98A9BC] border border-[#1F2D3D]'
                }`}
              >
                {isHoveringHistory ? 'INSPECTED BAR' : 'LATEST 1M BAR'}
              </span>
              <span className="font-mono-tabular text-[#98A9BC]">
                {formatUtcTime(activeReadout.timeSec * 1000, false)}
              </span>
              <span className="font-mono-tabular text-[#E8EEF5]">
                O <span className="text-[#CBD5E1]">{formatUsd(activeReadout.open)}</span>
              </span>
              <span className="font-mono-tabular text-[#E8EEF5]">
                H <span className="text-[#14B8A6]">{formatUsd(activeReadout.high)}</span>
              </span>
              <span className="font-mono-tabular text-[#E8EEF5]">
                L <span className="text-[#F06464]">{formatUsd(activeReadout.low)}</span>
              </span>
              <span className="font-mono-tabular text-[#E8EEF5]">
                C <span className="font-semibold">{formatUsd(activeReadout.close)}</span>
              </span>
              {activeReadout.volume !== null && (
                <span className="hidden xl:inline font-mono-tabular text-[#98A9BC]">
                  V {activeReadout.volume.toFixed(1)}
                </span>
              )}
            </>
          ) : (
            <span className="text-[#98A9BC]">
              {candlesMode === 'sampled_decisions_only'
                ? 'Settlement reference · sampled'
                : 'No 1m candles loaded'}
            </span>
          )}
        </div>

        {/* Overlay & View Controls */}
        <div className="flex items-center gap-1.5 flex-wrap">
          {candlesMode === 'ohlcv' && <>
          <button
            type="button"
            onClick={() => setShowLevels((v) => !v)}
            aria-pressed={showLevels}
            title="Toggle dynamic levels (chart-only 2-bar swing heuristic or engine levels)"
            className={`inline-flex items-center gap-1 px-2 py-1 text-[11px] font-medium rounded-sm border transition-colors whitespace-nowrap cursor-pointer ${
              showLevels
                ? 'bg-[#1D2B3B] text-[#E8EEF5] border-[#334861]'
                : 'bg-[#0B1016] text-[#6C7F94] border-[#182330] hover:text-[#98A9BC]'
            }`}
          >
            <Layers className="w-3 h-3" aria-hidden="true" />
            Levels ({levels.length})
          </button>

          <button
            type="button"
            onClick={() => setShowVolume((v) => !v)}
            aria-pressed={showVolume}
            className={`px-2 py-1 text-[11px] font-medium rounded-sm border transition-colors whitespace-nowrap cursor-pointer ${
              showVolume
                ? 'bg-[#1D2B3B] text-[#E8EEF5] border-[#334861]'
                : 'bg-[#0B1016] text-[#6C7F94] border-[#182330] hover:text-[#98A9BC]'
            }`}
          >
            Volume
          </button>

          <button
            type="button"
            onClick={() => setShowWindowShade((v) => !v)}
            aria-pressed={showWindowShade}
            className={`px-2 py-1 text-[11px] font-medium rounded-sm border transition-colors whitespace-nowrap cursor-pointer ${
              showWindowShade
                ? 'bg-[#1D2B3B] text-[#E8EEF5] border-[#334861]'
                : 'bg-[#0B1016] text-[#6C7F94] border-[#182330] hover:text-[#98A9BC]'
            }`}
          >
            15m Grid
          </button>

          <button
            type="button"
            onClick={() => setShowTradeMarkers((v) => !v)}
            aria-pressed={showTradeMarkers}
            className={`px-2 py-1 text-[11px] font-medium rounded-sm border transition-colors whitespace-nowrap cursor-pointer ${
              showTradeMarkers
                ? 'bg-[#1D2B3B] text-[#E8EEF5] border-[#334861]'
                : 'bg-[#0B1016] text-[#6C7F94] border-[#182330] hover:text-[#98A9BC]'
            }`}
          >
            Trades
          </button>
          </>}

          <button
            type="button"
            onClick={() => setFollowLatest((v) => !v)}
            aria-pressed={followLatest}
            title="Lock viewport to latest bar"
            className={`inline-flex items-center gap-1 px-2 py-1 text-[11px] font-medium rounded-sm border transition-colors whitespace-nowrap cursor-pointer ${
              followLatest
                ? 'bg-[#3B82F6]/20 text-[#93C5FD] border-[#3B82F6]/45'
                : 'bg-[#0B1016] text-[#98A9BC] border-[#182330] hover:text-[#E8EEF5]'
            }`}
          >
            {followLatest ? (
              <Lock className="w-3 h-3" aria-hidden="true" />
            ) : (
              <Unlock className="w-3 h-3" aria-hidden="true" />
            )}
            Follow
          </button>

          <button
            type="button"
            onClick={handleResetView}
            title="Reset chart zoom"
            className="inline-flex items-center gap-1 px-2 py-1 text-[11px] font-medium rounded-sm bg-[#0B1016] text-[#98A9BC] hover:text-[#E8EEF5] border border-[#182330] transition-colors whitespace-nowrap cursor-pointer"
          >
            <Scan className="w-3 h-3" aria-hidden="true" />
            Reset
          </button>
        </div>
      </div>

      {/* Demo Scenario & Simulated Clock Strip (only visible in Terminal Demo mode) */}
      {showDemoControls && (
        <div className="px-3 py-1.5 bg-[#0E151F] border-b border-[#182330] flex flex-wrap items-center justify-between gap-2 text-[11.5px]">
          <div className="flex items-center gap-1.5 flex-wrap">
            <span className="text-[#98A9BC] font-medium mr-1">Demo scenario:</span>
            {SCENARIO_OPTIONS.map((sc) => (
              <button
                key={sc.id}
                type="button"
                onClick={() => onSelectDemoScenario(sc.id)}
                className={`px-2 py-0.5 rounded-sm border transition-colors whitespace-nowrap cursor-pointer ${
                  demoScenario === sc.id
                    ? 'bg-[#F59E0B]/15 text-[#FBBF24] border-[#F59E0B]/45 font-medium'
                    : 'bg-[#0B1016] text-[#98A9BC] border-[#1F2D3D] hover:text-[#E8EEF5]'
                }`}
              >
                {sc.label}
              </button>
            ))}
          </div>

          <div className="flex items-center gap-1.5 shrink-0">
            <span className="font-mono-tabular text-[#6C7F94] hidden sm:inline">
              Sim clock: {formatUtcTime(clockMs, true)}
            </span>
            <button
              type="button"
              onClick={onToggleDemoPlay}
              className="inline-flex items-center gap-1 px-2 py-0.5 rounded-sm bg-[#16202C] hover:bg-[#1D2B3B] text-[#E8EEF5] border border-[#2C3E52] transition-colors whitespace-nowrap cursor-pointer"
            >
              {demoPlaying ? (
                <>
                  <Pause className="w-3 h-3" aria-hidden="true" />
                  Pause
                </>
              ) : (
                <>
                  <Play className="w-3 h-3" aria-hidden="true" />
                  Resume
                </>
              )}
            </button>
            <button
              type="button"
              onClick={() => onStepDemoSeconds(10)}
              title="Advance simulated clock by 10 seconds"
              className="inline-flex items-center gap-1 px-2 py-0.5 rounded-sm bg-[#0B1016] hover:bg-[#16202C] text-[#98A9BC] hover:text-[#E8EEF5] border border-[#1F2D3D] transition-colors whitespace-nowrap cursor-pointer"
            >
              <FastForward className="w-3 h-3" aria-hidden="true" />
              +10s
            </button>
            <button
              type="button"
              onClick={onRestartDemo}
              title="Reset demo to exact opening fixture (14:08:18 UTC)"
              className="inline-flex items-center gap-1 px-2 py-0.5 rounded-sm bg-[#0B1016] hover:bg-[#16202C] text-[#98A9BC] hover:text-[#E8EEF5] border border-[#1F2D3D] transition-colors whitespace-nowrap cursor-pointer"
            >
              <RotateCcw className="w-3 h-3" aria-hidden="true" />
              Restart
            </button>
          </div>
        </div>
      )}

      {/* Optional Chart Notice (e.g., sampled points mode, locate feedback, or empty candles) */}
      {(chartNotice || candlesMode === 'sampled_decisions_only') && (
        <div className="px-3 py-1.5 bg-[#16202C] border-b border-[#1F2D3D] flex items-center justify-between gap-2 text-[11.5px] text-[#CBD5E1]">
          <span>
            {chartNotice ??
              (sampledDecisionPoints.length
                ? sampledDecisionPoints.length + ' observations · Each dot is a recorded settlement reference.'
                : 'Waiting for settlement reference observations.')}
          </span>
          {chartNotice && (
            <button
              type="button"
              onClick={onClearNotice}
              className="text-[#98A9BC] hover:text-[#E8EEF5] text-[11px] whitespace-nowrap cursor-pointer"
            >
              Dismiss
            </button>
          )}
        </div>
      )}

      {/* Main Chart Viewport + Synced SVG Overlay (15m window shade, dividers, dynamic levels) */}
      <div className="relative flex-1 min-h-[340px] h-[390px] sm:h-[420px] bg-[#0D131B]">
        <div
          ref={containerRef}
          data-testid="candle-chart-canvas"
          className="w-full h-full"
        />

        {/* Synced Non-Interactive SVG Overlay (z-10 above Lightweight Charts canvas) */}
        {overlayGeom.width > 0 && overlayGeom.height > 0 && (
          <svg
            aria-hidden="true"
            width={overlayGeom.width}
            height={overlayGeom.height}
            className="pointer-events-none absolute inset-0 z-10 overflow-hidden"
          >
            {/* Active 15-minute window subtle shade */}
            {showWindowShade && overlayGeom.activeWindowRect && (
              <rect
                x={overlayGeom.activeWindowRect.x1}
                y={0}
                width={Math.max(0, overlayGeom.activeWindowRect.x2 - overlayGeom.activeWindowRect.x1)}
                height={Math.max(0, overlayGeom.height - 26)}
                fill="rgba(59, 130, 246, 0.075)"
              />
            )}

            {/* 15-minute UTC boundary dividers */}
            {showWindowShade &&
              overlayGeom.dividers.map((d) => (
                <g key={`div-${d.label}-${Math.round(d.x)}`}>
                  <line
                    x1={d.x}
                    x2={d.x}
                    y1={0}
                    y2={Math.max(0, overlayGeom.height - 26)}
                    stroke="rgba(148, 163, 184, 0.22)"
                    strokeWidth="1"
                    strokeDasharray="3 4"
                  />
                  <rect
                    x={d.x + 3}
                    y={4}
                    width={36}
                    height={14}
                    rx={2}
                    fill="rgba(11, 16, 22, 0.8)"
                  />
                  <text
                    x={d.x + 6}
                    y={14}
                    fill="#98A9BC"
                    fontSize="10"
                    fontFamily="IBM Plex Mono, monospace"
                  >
                    {d.label}
                  </text>
                </g>
              ))}

            {/* Confirmed Dynamic Levels (drawn strictly from confirmation time onward) */}
            {showLevels &&
              overlayGeom.levelLines.map((lvl) => {
                const stroke =
                  lvl.origin === 'engine'
                    ? '#A78BFA'
                    : lvl.kind === 'swing_high'
                      ? 'rgba(240, 100, 100, 0.72)'
                      : 'rgba(20, 184, 166, 0.72)';
                const rightEdge = Math.max(lvl.x1 + 20, overlayGeom.width - 78);
                const tagText = `${lvl.label} ${formatUsd(lvl.price, 0)}`;
                const tagWidth = Math.max(118, tagText.length * 6.2 + 8);
                const tagX = Math.max(4, Math.min(lvl.x1 + 5, rightEdge - tagWidth));
                return (
                  <g key={lvl.id}>
                    <line
                      x1={lvl.x1}
                      x2={rightEdge}
                      y1={lvl.y}
                      y2={lvl.y}
                      stroke={stroke}
                      strokeWidth="1"
                      strokeDasharray="4 3"
                    />
                    <circle cx={lvl.x1} cy={lvl.y} r="2.5" fill={stroke} />
                    <rect
                      x={tagX}
                      y={lvl.y - 15}
                      width={tagWidth}
                      height={14}
                      rx={2}
                      fill="rgba(13, 19, 27, 0.85)"
                    />
                    <text
                      x={tagX + 4}
                      y={lvl.y - 5}
                      fill={stroke}
                      fontSize="9.5"
                      fontFamily="IBM Plex Mono, monospace"
                    >
                      {tagText}
                    </text>
                  </g>
                );
              })}
          </svg>
        )}

        {/* Empty state overlay when Connected mode has no candles */}
        {candlesMode === 'ohlcv' && candles.length === 0 && (
          <div className="absolute inset-0 z-20 flex items-center justify-center bg-[#0D131B]/85 px-4 text-center">
            <div className="max-w-md space-y-1.5">
              <div className="text-sm font-semibold text-[#E8EEF5]">
                No 1-minute candle stream available
              </div>
              <p className="text-xs text-[#98A9BC]">
                {provenance === 'connected'
                  ? 'Connected read-only mode does not silently fall back to demo candles. Configure BTC_BRIDGE_URL in Settings or switch back to Demo / Replay.'
                  : 'Advance the clock or import a bundle with 1m OHLCV candles to populate the chart.'}
              </p>
            </div>
          </div>
        )}
      </div>

      {/* Quiet Chart Footer: Legend + Level Origin Disclosure + Required TradingView Attribution */}
      <div className="px-3 py-1.5 bg-[#0E151F] border-t border-[#182330] flex flex-wrap items-center justify-between gap-2 text-[11px] text-[#6C7F94]">
        <div className="flex flex-wrap items-center gap-x-3 gap-y-1">
          <span>
            <span className="text-[#F59E0B] font-mono-tabular">---</span> Target strike
          </span>
          <span>
            <span className="text-[#3B82F6] font-mono-tabular">───</span> Settlement ref
          </span>
          {candlesMode === 'ohlcv' && <span>
            Dynamic levels:{' '}
            <span className="text-[#98A9BC]">
              {levels.some((l) => l.origin === 'engine')
                ? 'Engine-supplied'
                : 'Chart-only 2-bar swing heuristic (drawn from confirmation onward; not fed into model)'}
            </span>
          </span>}
        </div>

        <a
          href="https://www.tradingview.com/lightweight-charts/"
          target="_blank"
          rel="noopener noreferrer"
          className="text-[#6C7F94] hover:text-[#98A9BC] underline underline-offset-2 whitespace-nowrap"
        >
          Charting by TradingView Lightweight Charts
        </a>
      </div>
    </section>
  );
}
