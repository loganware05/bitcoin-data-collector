import { useEffect, useState } from 'react';
import type { MarketSnapshot, TimedBook } from '../domain/types';
import { deduplicateTrades } from '../domain/trades';

export function useLocalMarket(ticker: string | null, clockMs: number) {
  const [snapshot, setSnapshot] = useState<MarketSnapshot | null>(null);
  const [books, setBooks] = useState<TimedBook[]>([]);
  const [failed, setFailed] = useState(false);
  useEffect(() => {
    setSnapshot(null);
    setBooks([]);
    setFailed(false);
    if (!ticker) return;
    const controller = new AbortController();
    let timer: number | undefined;
    async function refresh() {
      try {
        const response = await fetch('/api/bridge/market', {
          signal: AbortSignal.any([controller.signal, AbortSignal.timeout(12_000)]),
        });
        if (!response.ok) throw new Error('Unavailable');
        const next: MarketSnapshot = await response.json();
        if (controller.signal.aborted || next.ticker !== ticker) return;
        setFailed(false);
        if (next.book) {
          const book = { ...next.book, ticker: next.ticker };
          setBooks(prev => (prev.at(-1)?.receivedAt ?? 0) < book.receivedAt ? [...prev, book].slice(-200) : prev);
        }
        setSnapshot(previous => {
          if (!previous || previous.ticker !== ticker) return next;
          const combine = (key: 'spot' | 'contracts') => {
            if (!next[key]) return null;
            return deduplicateTrades([...next[key], ...(previous[key] ?? [])]).slice(0, 200);
          };
          return { ...next, contracts: combine('contracts'), spot: combine('spot') };
        });
      } catch {
        if (!controller.signal.aborted) {
          setFailed(true);
          setSnapshot(null);
        }
      } finally {
        if (!controller.signal.aborted) timer = window.setTimeout(refresh, 5000);
      }
    }
    void refresh();
    return () => {
      controller.abort();
      window.clearTimeout(timer);
    };
  }, [ticker]);
  const current = ticker && snapshot?.ticker === ticker ? snapshot : null;
  const expired = current && clockMs - current.receivedAt > 20_000;
  return { books, market: expired ? null : current, marketFailed: failed || Boolean(expired) };
}
