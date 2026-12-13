import { memo, useEffect, useMemo, useState } from 'react';
import {
  arms, experimentHealth, netHistory, strategies, windowMs, type Arm, type Experiment, type ExperimentTrade,
} from '../domain/experiment';
import { formatAgeSeconds, formatProbabilityPct, formatQuoteCents, formatSignedPnlUsd, formatUsd } from '../domain/format';
import { useExperiment } from '../state/useExperiment';

const colors = { original: '#80BCFF', timed: '#FCD584', cap: '#C4AAFF' };
const pattern = { original: 'none', timed: '7 4', cap: '2 3' };
const panel = 'rounded border border-[#26384A] bg-[#0D141D] p-3';
const stamp = (time: number, seconds = true) =>
  new Date(time).toISOString().slice(5, seconds ? 19 : 16).replace('T', ' ');
const quote = (n: number | null) => n === null ? '—' : formatQuoteCents(n);

function Net({ value }: { value: number | null }) {
  return <span className={'font-mono-tabular ' + (!value ? 'text-[#E8EEF5]' :
    value > 0 ? 'text-[#5EEAD4]' : 'text-[#FF9090]')}>
    {value === null ? '—' : formatSignedPnlUsd(value)}
  </span>;
}

function Strategy({ arm, summary }: { arm: Arm; summary: Experiment['summary'][Arm] }) {
  const s = summary;
  const rate = (value: number) => s.closed ? formatProbabilityPct(value / s.closed) : '—';
  return (
    <article className={panel} aria-label={strategies[arm]}>
      <h3 className="font-semibold text-sm" style={{ color: colors[arm] }}>{strategies[arm]}</h3>
      <div className="flex flex-wrap items-baseline justify-between gap-x-2 pt-1 pb-2 mb-2 border-b border-[#26384A]">
        <span>Realized net</span>
        <strong className="text-xl"><Net value={s.net} /></strong>
      </div>
      <dl className="grid grid-cols-2 gap-x-2 gap-y-2">
        {Object.entries({
          Signals: s.signals, Waiting: s.waiting, Missed: s.missed, Open: s.open,
          Closed: s.closed, 'Wins / losses': s.wins + ' / ' + s.losses,
          'Direction accuracy': rate(s.correct), 'Win rate': rate(s.wins),
        }).map(([name, value]) => (
          <div key={name} className="flex flex-wrap items-baseline justify-between gap-x-1 even:border-l even:border-[#26384A] even:pl-2">
            <dt>{name}</dt><dd className="text-[#E8EEF5] font-mono-tabular">{value}</dd>
          </div>
        ))}
      </dl>
    </article>
  );
}

const History = memo(function History({ trades, start, end }: { trades: ExperimentTrade[]; start: number; end: number }) {
  const points = netHistory(trades);
  if (!points.length) return <p className={panel}>Waiting for the first verified settlement. Net and rates are pending.</p>;
  const values = points.flatMap(p => arms.map(a => p.totals[a] ?? 0));
  const low = Math.min(0, ...values);
  const high = Math.max(0, ...values) || (low === 0 ? 1 : 0);
  const x = (time: number) => 1000 * (time - start) / (end - start);
  const y = (value: number) => 7 + 106 * (high - value) / (high - low);
  return (
    <section className={panel} aria-label="Cumulative realized net">
      <div className="flex flex-wrap gap-x-5 gap-y-2 mb-3">
        <h3 className="font-semibold text-[#E8EEF5]">Cumulative realized net</h3>
        {arms.map(arm => (
          <span key={arm} className="flex gap-1.5 items-center" style={{ color: colors[arm] }}>
            <svg width="22" height="4" aria-hidden="true">
              <path d="M0 2 H22" stroke="currentColor" strokeWidth="2" strokeDasharray={pattern[arm]} />
            </svg>
            {strategies[arm]} <Net value={points.at(-1)!.totals[arm]} />
          </span>
        ))}
      </div>
      <div className="flex gap-2 text-[11px] font-mono-tabular">
        <div className="flex flex-col justify-between text-right h-[120px]">
          <span>{formatSignedPnlUsd(high)}</span><span>{formatSignedPnlUsd(low)}</span>
        </div>
        <div className="min-w-0 flex-1">
          <svg viewBox="-2 0 1004 120" preserveAspectRatio="none" className="w-full h-[120px]" role="img"
            aria-label="Realized net after fees by settlement time. Exact values in the settlement table below.">
            {[...new Set([high, 0, low])].map(n => <line key={n} x2="1000" y1={y(n)} y2={y(n)}
              stroke={n === 0 ? '#7389A2' : '#24374B'} strokeDasharray={n === 0 ? '4 4' : undefined} />)}
            {arms.map((arm, i) => {
              const steps = points.filter(p => p.totals[arm] !== null)
                .map((p, index) => (index ? 'H' : 'M') + x(p.time) + (index ? '' : ' ' + y(0))
                  + 'V' + y(p.totals[arm]!));
              if (!steps.length) return null;
              return <path key={arm} d={steps.join('') + 'H1000'}
                fill="none" stroke={colors[arm]} strokeWidth={3 - i / 2} vectorEffect="non-scaling-stroke"
                strokeDasharray={pattern[arm]} />;
            })}
          </svg>
          <div className="flex flex-wrap justify-between"><span>{stamp(start, false)}</span><span>{stamp(end, false)} UTC</span></div>
        </div>
      </div>
      <details className="mt-2">
        <summary className="cursor-pointer text-[#93C5FD] py-1">Settlement table · {points.length} {points.length === 1 ? 'timestamp' : 'timestamps'}</summary>
        <div className="overflow-auto max-h-60" tabIndex={0} role="region" aria-label="Cumulative results">
          <table className="w-full text-right whitespace-nowrap">
            <thead className="sticky top-0 bg-[#16202C]"><tr><th className="p-2 text-left">Settled UTC</th>
              {arms.map(a => <th key={a} className="p-2">{strategies[a]}</th>)}</tr></thead>
            <tbody>{points.map(p => <tr key={p.time}><th className="p-2 text-left font-normal">{stamp(p.time)}</th>
              {arms.map(a => <td className="p-2" key={a}><Net value={p.totals[a]} /></td>)}</tr>)}</tbody>
          </table>
        </div>
      </details>
    </section>
  );
});

const Positions = memo(function Positions({ trades }: { trades: ExperimentTrade[] }) {
  const [filter, setFilter] = useState<Arm | 'all'>('all');
  const [limit, setLimit] = useState(8);
  const rows = useMemo(() => trades.filter(t => filter === 'all' || t.arm === filter)
    .sort((a, b) => b.signal - a.signal || arms.indexOf(a.arm) - arms.indexOf(b.arm)), [trades, filter]);
  return (
    <section className={panel} aria-label="Recent positions">
      <div className="flex flex-wrap items-center justify-between gap-2 mb-2">
        <h3 className="font-semibold text-[#E8EEF5]">Recent positions · {rows.length}</h3>
        <select className="rounded border border-[#34465A] bg-[#16202C] px-2 py-1.5 text-[#E8EEF5]"
          aria-label="Filter positions by strategy" value={filter}
          onChange={event => { setFilter(event.target.value as Arm | 'all'); setLimit(8); }}>
          <option value="all">All strategies</option>
          {arms.map(arm => <option value={arm} key={arm}>{strategies[arm]}</option>)}
        </select>
      </div>
      {!rows.length && <p className="py-2">No signals recorded yet.</p>}
      <ul>
        {rows.slice(0, limit).map(t => (
          <li className="border-t border-[#26384A] py-2 grid gap-2 lg:grid-cols-[1.2fr_2fr_1.1fr]"
            key={t.arm + t.open}>
            <div>
              <strong style={{ color: colors[t.arm] }}>{strategies[t.arm]}</strong>
              <div className="font-mono-tabular break-all">{t.ticker}</div>
            </div>
            <dl className="flex flex-wrap gap-x-4 gap-y-1 font-mono-tabular lg:justify-between lg:pr-8">
              <div><dt>Signal UTC</dt><dd className="text-[#E8EEF5]">{stamp(t.signal)}</dd></div>
              <div><dt>Side</dt><dd className="text-[#E8EEF5]">{t.side.toUpperCase()}</dd></div>
              <div><dt>Ask</dt><dd className="text-[#E8EEF5]">{quote(t.ask)}</dd></div>
              <div><dt>Fill</dt><dd className="text-[#E8EEF5]">{quote(t.price)}</dd></div>
              <div><dt>Fee</dt><dd className="text-[#E8EEF5]">{t.fee === null ? '—' : formatUsd(t.fee)}</dd></div>
            </dl>
            <div>
              <div className="flex justify-between gap-2">
                <span className="first-letter:uppercase text-[#E8EEF5]">{t.status}{t.reason && ' · ' + t.reason}</span>
                <span>Net <Net value={t.net} /></span>
              </div>
              {t.settled && <span>Settled {t.outcome?.toUpperCase()} · {stamp(t.settled)} UTC</span>}
            </div>
          </li>
        ))}
      </ul>
      {rows.length > limit && <button type="button" className="py-2 text-[#93C5FD] cursor-pointer"
        onClick={() => setLimit(n => n + 16)}>Show more positions</button>}
    </section>
  );
});

export function ForwardExperiment({ clockMs, onReady }: { clockMs: number; onReady?: () => void }) {
  const { run, error } = useExperiment();
  // A short loading message does not leave enough room to scroll the results into view.
  const ready = Boolean(run || error);
  useEffect(() => { if (ready) onReady?.(); }, [ready, onReady]);
  if (!run) return <p role="status" className="p-4 text-xs text-[#FCD584]">{error || 'Loading forward experiment…'}</p>;
  const health = experimentHealth(run, clockMs);
  const total = (run.end - run.start) / windowMs;
  const age = run.lastSample === null ? null : Math.max(0, (clockMs - run.lastSample) / 1000);
  return (
    <section aria-label="Forward experiment" className="p-3 space-y-3 text-xs text-[#ADC0D5]">
      {error && <p role="alert" className="p-2 rounded bg-[#332813] text-[#FCD584]">
        {error} Last successful snapshot from {stamp(run.updated)} UTC.
      </p>}
      <div className="grid gap-3 lg:grid-cols-2 items-center">
        <div className="space-y-1">
          <div className="flex flex-wrap gap-2 items-center">
            <h2 className="text-sm text-[#E8EEF5] font-semibold">Forward experiment</h2>
            <span role="status" className={error || health !== run.phase ? 'text-[#FCD584]' : 'text-[#7DD3FC]'}>
              {run.phase}{health !== run.phase && ' · ' + health}
            </span>
          </div>
          <p className="font-mono-tabular">{new Date(run.start).getUTCFullYear()} · {stamp(run.start, false)} – {stamp(run.end, false)} UTC</p>
          <p>Updated {stamp(run.updated)} UTC · Sample {age === null ? 'pending' :
            (age >= 3600 ? Math.floor(age / 3600) + 'h' : formatAgeSeconds(age)) + ' ago'}</p>
        </div>
        <div className="space-y-2">
          <div className="flex justify-between gap-2 flex-wrap">
            <span className="text-[#E8EEF5]">{run.completed} / {total} markets elapsed</span>
            <span>{run.limited} limited · {run.missing} missing</span>
          </div>
          <div role="progressbar" aria-label="Markets elapsed" aria-valuenow={run.completed} aria-valuemax={total}
            className="h-1.5 overflow-hidden rounded bg-[#32465E]">
            <div className="h-full bg-[#80BCFF]" style={{ width: (100 * run.completed / total) + '%' }} />
          </div>
        </div>
      </div>
      <div className="grid gap-2 md:grid-cols-3">
        {arms.map(arm => <Strategy key={arm} arm={arm} summary={run.summary[arm]} />)}
      </div>
      <p className="leading-relaxed">Five paper contracts per fill. Positions can overlap across strategies.
        Direction accuracy counts correct sides. Win rate counts profitable closes after fees. Both use only closed positions.</p>
      <History trades={run.trades} start={run.start} end={run.updated} />
      <Positions trades={run.trades} />
    </section>
  );
}
