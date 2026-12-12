import type { TradeRecord } from './types';

export interface EnrichedTrade extends TradeRecord {
  premiumUsd: number | null;
  maxPayoutUsd: number | null;
}

/**
 * Deduplicates trades by trade_id (or composite fallback key) and sorts newest-first.
 */
export function deduplicateTrades(trades: TradeRecord[]): TradeRecord[] {
  const seen = new Set<string>();
  const unique: TradeRecord[] = [];

  for (const t of trades) {
    const key = t.trade_id
      ? `${t.venue_kind}:${t.trade_id}`
      : `${t.venue_kind}:${t.timestamp}:${t.contract_ticker ?? 'spot'}:${t.price}:${t.quantity}`;
    if (seen.has(key)) continue;
    seen.add(key);
    unique.push(t);
  }

  return unique.sort((a, b) => Date.parse(b.timestamp) - Date.parse(a.timestamp) || b.trade_id.localeCompare(a.trade_id));
}

/**
 * Computes Kalshi contract premium (decimal price * quantity) vs maximum payout ($1 * quantity).
 * For BTC spot exchange trades, notional USD = price * quantity and maxPayoutUsd is null.
 */
export function enrichTrade(trade: TradeRecord): EnrichedTrade {
  if (trade.venue_kind === 'kalshi_contract') {
    const hasKnownQuotedSide = trade.side === 'YES' || trade.side === 'NO';
    const premiumUsd =
      hasKnownQuotedSide && Number.isFinite(trade.price) && Number.isFinite(trade.quantity)
        ? Math.round(trade.price * trade.quantity * 100) / 100
        : null;
    const maxPayoutUsd =
      Number.isFinite(trade.quantity) ? Math.round(trade.quantity * 100) / 100 : null;
    return { ...trade, premiumUsd, maxPayoutUsd };
  }

  const notionalUsd =
    Number.isFinite(trade.price) && Number.isFinite(trade.quantity)
      ? Math.round(trade.price * trade.quantity * 100) / 100
      : null;
  return { ...trade, premiumUsd: notionalUsd, maxPayoutUsd: null };
}

/**
 * Filters Kalshi active-contract executions strictly by active contract ticker,
 * minimum contract quantity, and minimum dollar premium.
 * Keeps BTC exchange spot prints strictly separate.
 */
export function filterLargeKalshiTrades(params: {
  trades: TradeRecord[];
  activeTicker: string | null;
  minContracts: number;
  minPremiumUsd: number;
}): EnrichedTrade[] {
  const { trades, activeTicker, minContracts, minPremiumUsd } = params;
  const deduped = deduplicateTrades(trades);

  return deduped
    .filter((t) => t.venue_kind === 'kalshi_contract')
    .filter((t) => (activeTicker ? t.contract_ticker === activeTicker : true))
    .map(enrichTrade)
    .filter((t) => {
      const meetsQty = t.quantity >= minContracts;
      const meetsPremium = t.premiumUsd !== null ? t.premiumUsd >= minPremiumUsd : t.price * t.quantity >= minPremiumUsd;
      return meetsQty || meetsPremium;
    });
}

export function filterBtcExchangeTrades(trades: TradeRecord[]): EnrichedTrade[] {
  return deduplicateTrades(trades)
    .filter((t) => t.venue_kind === 'btc_exchange')
    .map(enrichTrade);
}
