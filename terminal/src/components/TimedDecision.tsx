import { useState, type ReactNode } from 'react';
import { timedDecision } from '../domain/experiment';
import { formatQuoteCents } from '../domain/format';
import { useExperiment } from '../state/useExperiment';

interface Market {
  now: number;
  ticker: string;
  close: number;
}

const fills = { waiting: 'Fill pending', missed: 'Missed · No fill', open: 'Paper fill · Open', closed: 'Paper fill · Closed' };

function Signal({ now, ticker, close }: Market) {
  const { run, error } = useExperiment();
  const result = timedDecision(error ? null : run, ticker, close, now);
  const trade = typeof result === 'string' ? null : result;
  const seconds = trade ? Math.floor((close - trade.signal) / 1000) : 0;
  const color = trade?.side === 'yes' ? 'text-teal-300' : 'text-red-300';
  return (
    <div role="status" aria-live="polite" className="rounded border border-slate-600 bg-[#16202C] p-3 text-xs space-y-1">
      <div className="text-slate-300">Paper decision · First timed signal</div>
      {trade ? <>
        <strong className={color + ' block text-xl'}>{trade.side.toUpperCase()}</strong>
        <div>{new Date(trade.signal).toISOString().slice(11, 19)} UTC · {Math.floor(seconds / 60)}:{String(seconds % 60).padStart(2, '0')} left</div>
        <div>Signal ask {formatQuoteCents(trade.ask)} · {fills[trade.status]}</div>
        {close - now < 180000 && <div>Window closed · Recorded signal</div>}
      </> : <strong className="block text-sm">{!run && !error ? 'Checking timed feed…' : String(result)}</strong>}
    </div>
  );
}

export function TimedDecision({ children, ...market }: Market & { children: ReactNode }) {
  const [enabled, setEnabled] = useState(false);
  return <>
    <button type="button" role="switch" aria-checked={enabled} onClick={() => setEnabled(!enabled)}
      className="flex w-full items-center justify-between gap-2 rounded py-1 text-xs font-medium focus-visible:outline-2 focus-visible:outline-sky-300 cursor-pointer">
      3–8 minutes left
      <span aria-hidden="true" className={'rounded-full px-3 py-1 ' + (enabled ? 'bg-teal-300 text-slate-950' : 'bg-slate-700 text-white')}>
        {enabled ? 'On' : 'Off'}
      </span>
    </button>
    {enabled ? <>
      <Signal {...market} />
      <div className="text-xs font-semibold text-slate-300">Base engine metrics &amp; plan</div>
    </> : children}
  </>;
}
