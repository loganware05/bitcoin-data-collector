export type AppView = 'terminal' | 'replay';
export type DataMode = 'demo' | 'connected';
export type RecordProvenance = 'demo' | 'imported' | 'connected';

export type DemoScenarioId =
  | 'no_trade'
  | 'illustrative_yes'
  | 'illustrative_no'
  | 'stale_feed'
  | 'missing_reference'
  | 'rollover';

export type RawRecommendation = 'BUY YES' | 'BUY NO' | 'NO TRADE' | string;
export type DisplayedRecommendation = 'BUY YES' | 'BUY NO' | 'NO TRADE' | 'AWAITING NEXT MARKET';

export interface PaperPlan {
  entry_price: number | null;
  cut_price: number | null;
  take_profit_price: number | null;
  liquidation_basis: 'early_exit' | 'settlement';
  source_note?: string;
}

export interface EngineLevel {
  id: string;
  price: number;
  kind: 'resistance' | 'support' | 'reference';
  label: string;
  confirmed_at_utc: string;
  origin: 'engine';
}

export interface RawDecisionReport {
  series: string;
  contract_ticker: string;
  event_ticker: string;
  title: string;
  open_time_utc: string;
  close_time_utc: string;
  timestamp: string;
  time_remaining_seconds: number | null;
  target_price: number | null;
  settlement_index: number | null;
  settlement_index_source: string | null;
  spot_price?: number | null;
  spot_source?: string | null;
  model_probability_up: number | null;
  model_probability_down: number | null;
  yes_bid: number | null;
  yes_ask: number | null;
  no_bid: number | null;
  no_ask: number | null;
  bid_ask_spread: number | null;
  fee_per_contract: number | null;
  yes_net_edge: number | null;
  no_net_edge: number | null;
  net_edge: number | null;
  liquidity_score: number | null;
  forecast_confidence: number | null;
  recommendation: RawRecommendation;
  reason: string;
  drivers: string[];
  approved_for_execution: boolean;
  counts_as_edge_evidence: boolean;
  paper_plan?: PaperPlan | null;
  engine_levels?: EngineLevel[];
  // Optional calibration/outcome fields in research bundles (never revealed before close_time_utc)
  settlement_outcome?: 'YES' | 'NO' | null;
  paper_closed_pnl?: number | null;
  paper_exit_status?: 'closed' | 'unresolved' | 'no_trade' | null;
}

export interface Candle {
  time_utc: string;
  time_sec: number;
  open: number;
  high: number;
  low: number;
  close: number;
  volume: number;
  source: string;
}

export type TradeVenueKind = 'kalshi_contract' | 'btc_exchange';

export interface TradeRecord {
  trade_id: string;
  timestamp: string;
  time_sec: number;
  contract_ticker: string | null;
  venue: string;
  venue_kind: TradeVenueKind;
  side: 'YES' | 'NO' | 'BUY' | 'SELL' | 'UNKNOWN';
  price: number; // Decimal 0..1 for Kalshi contract, USD for BTC exchange
  quantity: number; // Contracts for Kalshi, BTC size for exchange
  source: string;
}

export interface DynamicLevel {
  id: string;
  price: number;
  kind: 'swing_high' | 'swing_low' | 'engine_resistance' | 'engine_support' | 'engine_reference';
  label: string;
  origin: 'engine' | 'chart_heuristic';
  originDescription: string;
  pivotTimeSec: number;
  confirmedTimeSec: number;
}

export interface SuppressionReason {
  code:
    | 'EXECUTION_ENABLED_REJECTED'
    | 'STALE_DECISION'
    | 'EXPIRED_WINDOW'
    | 'MISSING_TARGET'
    | 'MISSING_SETTLEMENT_REF'
    | 'MISSING_QUOTES'
    | 'CROSSED_QUOTES'
    | 'INVALID_PROBABILITIES'
    | 'TICKER_MISMATCH'
    | 'DISCONNECTED'
    | 'NO_REPORT';
  message: string;
}

export interface EvidenceEligibility {
  eligible: boolean;
  label: string;
  detail: string;
  engineSourceClaim: string;
}

export interface EvaluatedDecision {
  raw: RawDecisionReport | null;
  displayedRecommendation: DisplayedRecommendation;
  isSuppressed: boolean;
  suppressionReasons: SuppressionReason[];
  primaryReason: string;
  timeRemainingSeconds: number;
  isExpired: boolean;
  signedDistanceToTarget: number | null;
  distanceDriverLabel: string;
  yesMidpoint: number | null;
  noMidpoint: number | null;
  modelVsMidpointPp: number | null;
  spreadComputed: number | null;
  sourceAgeSeconds: number | null;
  isStale: boolean;
  eligibility: EvidenceEligibility;
  paperPlanAvailable: boolean;
  paperPlan: PaperPlan | null;
}

export interface ContractDecisionEntry {
  contract_ticker: string;
  event_ticker: string;
  open_time_utc: string;
  close_time_utc: string;
  firstTimestamp: string;
  latestTimestamp: string;
  updateCount: number;
  initialRecommendation: RawRecommendation;
  latestRaw: RawDecisionReport;
  latestEvaluated: EvaluatedDecision;
  updates: Array<{
    timestamp: string;
    rawRecommendation: RawRecommendation;
    displayedRecommendation: DisplayedRecommendation;
    yesNetEdge: number | null;
    noNetEdge: number | null;
    reason: string;
    isSuppressed: boolean;
  }>;
}

export type FeedStatus = 'healthy' | 'stale' | 'inactive_ok' | 'degraded' | 'disconnected' | 'unavailable';

export interface FeedHealthEntry {
  feed: 'decision' | 'candles' | 'trades';
  label: string;
  source: string;
  sourceTimestampUtc: string | null;
  receivedAtUtc: string | null;
  ageSeconds: number | null;
  thresholdSeconds: number;
  status: FeedStatus;
  detail: string;
}

export interface WindowOutcomeRecord {
  contract_ticker: string;
  close_time_utc: string;
  settlement_price: number | null;
  outcome: 'YES' | 'NO' | 'MISSING' | 'UNRESOLVED';
  paper_closed_pnl: number | null;
  exit_status: 'closed' | 'unresolved' | 'no_trade' | 'missing_market';
}

export interface ReplayBundle {
  research?: import('./research').Research;
  schema_version: string;
  provenance: RecordProvenance;
  label: string;
  imported_at_utc?: string;
  decisions: RawDecisionReport[];
  candles: Candle[];
  trades: TradeRecord[];
  outcomes: WindowOutcomeRecord[];
  books?: TimedBook[];
  candlesMode: 'ohlcv' | 'sampled_decisions_only';
}

export interface ImportValidationResult {
  bundle: ReplayBundle | null;
  acceptedDecisions: number;
  acceptedCandles: number;
  acceptedTrades: number;
  rejectedRows: Array<{ index: number; reason: string }>;
  warnings: string[];
  error: string | null;
}

export interface ExportedWindowArtifact {
  schema_version: 'btc15.window_export.v1';
  exported_at_utc: string;
  provenance: {
    mode: RecordProvenance;
    view: AppView;
    label: string;
    paper_only: true;
    credentials_included: false;
  };
  clock_utc: string;
  contract_ticker: string;
  window_open_utc: string | null;
  window_close_utc: string | null;
  displayed_status: {
    recommendation: DisplayedRecommendation;
    is_suppressed: boolean;
    suppression_reasons: SuppressionReason[];
    primary_reason: string;
    eligibility: EvidenceEligibility;
  };
  raw_decision: RawDecisionReport | null;
  window_decisions: RawDecisionReport[];
  window_candles: Candle[];
  window_trades: TradeRecord[];
  window_books?: TimedBook[];
}

export interface TerminalSettings {
  decisionTimeoutSeconds: number; // default 30s for 10-15s monitor cadence
  candleTimeoutSeconds: number; // default 120s
  tradeInactivitySeconds: number; // default 300s (inactive tape is not a dead connection)
  pollIntervalSeconds: number; // default 10s
  minTradeContracts: number;
  minTradePremiumUsd: number;
}

export interface BridgeStatusResponse {
  localCollector?: boolean;
  marketFeeds?: boolean;
  statusUnavailable?: boolean;
  configured: boolean;
  enabled: boolean;
  sharedPreviewBlocked: boolean;
  reason: string;
  allowedEndpoints: string[];
  configuredOriginHost: string | null;
}

export interface BidLevel {
  price: number;
  size: number;
}

export interface ContractBook {
  yes: BidLevel[];
  no: BidLevel[];
  receivedAt: number;
}

export interface MarketSnapshot {
  ticker: string;
  candles: Candle[] | null;
  contracts: TradeRecord[] | null;
  spot: TradeRecord[] | null;
  book: ContractBook | null;
  receivedAt: number;
}

export interface TimedBook extends ContractBook {
  ticker: string;
}
