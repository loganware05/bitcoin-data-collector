import type { SessionPerformanceSummary } from './performance';

export interface PaperAttempt {
  ticker: string;
  side: 'YES' | 'NO';
  closeMs: number;
  receivedMs: number;
  target: number;
  quantity: number;
  price: number;
  fees: number;
  slippage: number;
  reason: 'filled' | 'partial' | 'price moved' | 'insufficient size';
}

export interface PaperSettlement {
  result: 'YES' | 'NO';
  settlementPrice: number;
  settledMs: number;
  net: number;
}

export type PaperPosition = PaperAttempt & {
  settlement: PaperSettlement | null;
  nextCheckMs: number;
};

export interface PaperSnapshot {
  message: string;
  checkedMs: number | null;
  positions: PaperPosition[];
  performance: SessionPerformanceSummary;
}
