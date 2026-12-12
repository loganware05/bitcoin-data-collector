import { readFileSync } from 'node:fs';
import { DEFAULT_SETTINGS } from '../src/domain/clock.ts';
import { evaluateDecisionReport } from '../src/domain/decision.ts';
import type { ContractBook, RawDecisionReport } from '../src/domain/types.ts';
import type { PaperAttempt, PaperSettlement } from '../src/domain/paper.ts';

const strategy = JSON.parse(readFileSync(new URL(
  '../../scripts/execution-gate/paper_strategy_kxbtc15m_v1.json', import.meta.url), 'utf8'));
const filters = strategy.filters;
const validScore = (x: number | null, min: number) => x !== null && x >= min && x <= 1;
const dollars = (x: number) => Math.round(x * 1e8) / 1e8;
export const validTicker = (ticker: string) => /^KXBTC15M-[A-Z0-9.-]{1,48}$/.test(ticker);

export function eligible(report: RawDecisionReport, now: number): boolean {
  const ts = Date.parse(report.timestamp);
  const close = Date.parse(report.close_time_utc);
  const remaining = (close - now) / 1000;
  if (strategy.approved_for_execution !== false || strategy.strategy_id !== 'paper_kxbtc15m_v1' ||
      report.approved_for_execution !== false || report.series !== 'KXBTC15M' || !validTicker(report.contract_ticker) ||
      !filters.sides.includes(report.recommendation) || !(ts <= now && now - ts <= 30_000) ||
      !(remaining >= filters.min_tte_seconds && remaining <= filters.max_tte_seconds) ||
      close - Date.parse(report.open_time_utc) !== 900_000 || close % 900_000 !== 0) return false;

  const evaluated = evaluateDecisionReport({ report, provenance: 'connected', clockMs: now, settings: DEFAULT_SETTINGS });
  const yes = report.recommendation === 'BUY YES';
  const ask = yes ? report.yes_ask : report.no_ask;
  const sideEdge = yes ? report.yes_net_edge : report.no_net_edge;
  const probability = yes ? report.model_probability_up : report.model_probability_down;
  return evaluated.eligibility.eligible && !evaluated.isSuppressed &&
    validScore(report.forecast_confidence, filters.min_confidence) &&
    validScore(report.liquidity_score, filters.min_liquidity_score) &&
    validScore(report.net_edge, filters.min_edge) && validScore(sideEdge, filters.min_edge) &&
    report.bid_ask_spread !== null && report.bid_ask_spread >= 0 && report.bid_ask_spread <= filters.max_spread + 1e-9 &&
    ask !== null && ask > 0 && ask <= filters.max_fill_price &&
    report.fee_per_contract !== null && report.fee_per_contract >= 0 && report.fee_per_contract < 1 &&
    probability !== null && probability - ask - report.fee_per_contract >= filters.min_edge - 1e-6;
}

// Only the best opposing bid supplies liquidity. Never assume price improvement beyond that level.
export function attempt(report: RawDecisionReport, book: ContractBook, now: number): PaperAttempt | null {
  if (!eligible(report, now) || !(book.receivedAt >= Date.parse(report.timestamp) &&
      book.receivedAt <= now && now - book.receivedAt <= 5000)) return null;
  const yes = report.recommendation === 'BUY YES';
  const y = book.yes[0], n = book.no[0];
  if (!y || !n || y.price + n.price >= 1 || 1 - y.price - n.price > filters.max_spread + 1e-9) return null;
  const level = yes ? n : y;
  const price = dollars(1 - level.price);
  const moved = price > (yes ? report.yes_ask! : report.no_ask!);
  const quantity = moved ? 0 : Math.min(5, Math.floor(level.size));
  return {
    ticker: report.contract_ticker, side: yes ? 'YES' : 'NO',
    closeMs: Date.parse(report.close_time_utc), receivedMs: book.receivedAt, target: report.target_price!,
    price, quantity, fees: dollars(report.fee_per_contract! * quantity),
    slippage: dollars(price * quantity * strategy.fill_model.slippage_bps / 10_000),
    reason: moved ? 'price moved' : !quantity ? 'insufficient size' : quantity < 5 ? 'partial' : 'filled',
  };
}

export function settle(position: PaperAttempt, data: unknown, now: number): PaperSettlement | null {
  if (!position.quantity || now < position.closeMs || !data || typeof data !== 'object' || !('market' in data) ||
      !data.market || typeof data.market !== 'object') return null;
  const m = data.market as Record<string, unknown>;
  if (m.ticker !== position.ticker || m.status !== 'finalized' || (m.result !== 'yes' && m.result !== 'no') ||
      typeof m.close_time !== 'string' || Date.parse(m.close_time) !== position.closeMs ||
      typeof m.settlement_ts !== 'string' || m.floor_strike !== position.target ||
      typeof m.expiration_value !== 'string' || !/^\d+(\.\d+)?$/.test(m.expiration_value) ||
      typeof m.settlement_value_dollars !== 'string' || !/^[01](\.0+)?$/.test(m.settlement_value_dollars)) return null;
  const settledMs = Date.parse(m.settlement_ts);
  const settlementPrice = Number(m.expiration_value);
  if (!(settledMs >= position.closeMs && settledMs <= now && Number.isFinite(settlementPrice) &&
      settlementPrice > 0) || (settlementPrice >= position.target) !== (m.result === 'yes') ||
      Number(m.settlement_value_dollars) !== Number(m.result === 'yes')) return null;
  const result = m.result === 'yes' ? 'YES' : 'NO';
  const payout = result === position.side ? 1 : 0;
  const net = dollars((payout - position.price) * position.quantity - position.fees - position.slippage);
  return { result, settlementPrice, settledMs, net };
}
