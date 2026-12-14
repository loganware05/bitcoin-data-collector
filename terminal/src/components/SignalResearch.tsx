import { Activity, ChevronDown } from 'lucide-react';
import { useEffect, useRef, useState } from 'react';
import { demoResearch, visibleResearch, type Research, type Sample } from '../domain/research';
import type { RawDecisionReport } from '../domain/types';
import './research.css';

const empty: Research = { samples: [], comparisons: [], synthetic: false };
const fmt = (n: number | null, digits = 2) =>
  n === null
    ? '—'
    : n.toLocaleString('en-US', { minimumFractionDigits: digits, maximumFractionDigits: digits });
const usd = (n: number | null) => (n === null ? '—' : '$' + fmt(n));
const pct = (n: number | null) => (n === null ? '—' : fmt(n * 100, 1) + '%');
const signed = (n: number | null) => (n === null ? '—' : (n > 0 ? '+' : '') + fmt(n, 2));
const utc = (n: number) => new Date(n).toISOString().slice(11, 19);
const age = (ts: number | null, clock: number) => (ts === null ? '—' : Math.floor((clock - ts) / 1000) + 's');
const cyan = '#54ded0',
  gold = '#f8c66c',
  blue = '#84b7ff';

type Series = { label: string; color: string; read: (s: Sample) => number | null; dashed?: boolean };
const charts: { name: string; series: Series[] }[] = [
  {
    name: 'BTC · USD',
    series: [
      { label: 'Index', color: cyan, read: (p) => p.index },
      { label: 'Target', color: gold, read: (p) => p.target, dashed: true },
      { label: 'VWAP', color: blue, read: (p) => p.vwap.value },
    ],
  },
  {
    name: 'Probability',
    series: [
      { label: 'YES mid', color: cyan, read: (p) => p.midpoint },
      { label: 'BTC model', color: blue, read: (p) => p.probability, dashed: true },
    ],
  },
  { name: 'Gap · pp', series: [{ label: '60s divergence', color: gold, read: (p) => p.gap.value }] },
];

function Plots({ points }: { points: Sample[] }) {
  const ref = useRef<HTMLDivElement>(null);
  const [width, setWidth] = useState(600);
  useEffect(() => {
    const observer = new ResizeObserver(([entry]) =>
      setWidth(Math.max(240, Math.floor(entry.contentRect.width))),
    );
    observer.observe(ref.current!);
    return () => observer.disconnect();
  }, []);
  const last = points.at(-1)!;
  const start = last.start,
    end = Math.max(start + 60000, last.at);
  const ticks = width > 520 ? 4 : 2;
  const x = (ts: number) => 65 + ((width - 89) * (ts - start)) / (end - start);
  return (
    <div ref={ref} className="sr-plots">
      {charts.map(({ name, series }, i) => {
        const values = series.flatMap((line) => points.map(line.read)).filter((v): v is number => v !== null);
        const max = Math.max(1, ...values.map(Math.abs));
        const low = i === 0 ? Math.min(...values) - 1 : i === 1 ? 0 : -max;
        const high = i === 0 ? Math.max(...values) + 1 : i === 1 ? 1 : max;
        const y = (v: number) => 10 + (82 * (high - v)) / (high - low);
        const label = (n: number) => (i === 1 ? pct(n) : fmt(n, i === 0 ? 0 : 1));
        return (
          <div key={name} className="sr-plot">
            <div className="sr-key">
              <strong>{name}</strong>
              {series.map((line) => (
                <span key={line.label}>
                  <i style={{ borderColor: line.color, borderTopStyle: line.dashed ? 'dashed' : 'solid' }} />
                  {line.label}{' '}
                  <b>
                    {line.read(last) === null
                      ? '—'
                      : i === 0
                        ? usd(line.read(last))
                        : label(line.read(last)!)}
                  </b>
                </span>
              ))}
            </div>
            <svg
              width="100%"
              height={i === 2 ? 122 : 102}
              role="img"
              aria-label={name + ' from ' + utc(start) + ' to ' + utc(last.at) + ' UTC'}
            >
              {[high, (low + high) / 2, low].map((n, j) => (
                <g key={j}>
                  <line
                    x1={65}
                    x2={width - 24}
                    y1={y(n)}
                    y2={y(n)}
                    stroke={i === 2 && j === 1 ? '#546579' : '#253343'}
                  />
                  <text x={57} y={y(n) + 4} textAnchor="end">
                    {label(n)}
                  </text>
                </g>
              ))}
              {Array.from({ length: ticks + 1 }, (_, k) => {
                const t = start + ((end - start) * k) / ticks;
                return (
                  <g key={k}>
                    <line x1={x(t)} x2={x(t)} y1={10} y2={92} stroke="#22303e" strokeDasharray="2 4" />
                    {i === 2 && (
                      <text x={x(t)} y={114} textAnchor="middle">
                        {utc(t).slice(0, 5)}
                      </text>
                    )}
                  </g>
                );
              })}
              {series.map((line) => {
                let previous: number | null = null;
                const dots: { x: number; y: number }[] = [];
                const path = points
                  .map((p) => {
                    const v = line.read(p);
                    if (v === null) {
                      previous = null;
                      return '';
                    }
                    const separate = previous === null || p.at - previous > 30000;
                    previous = p.at;
                    if (separate || p === last) dots.push({ x: x(p.at), y: y(v) });
                    return (separate ? 'M' : 'L') + x(p.at) + ' ' + y(v);
                  })
                  .join(' ');
                return (
                  <g key={line.label} stroke={line.color}>
                    <path
                      d={path}
                      fill="none"
                      strokeWidth={2}
                      strokeDasharray={line.dashed ? '6 4' : undefined}
                    />
                    {dots.map((dot, j) => (
                      <circle key={j} cx={dot.x} cy={dot.y} r={2.3} fill={line.color} />
                    ))}
                  </g>
                );
              })}
              {!values.length && (
                <text x={width / 2} y={42}>
                  No samples
                </text>
              )}
            </svg>
          </div>
        );
      })}
    </div>
  );
}

function Details({ p }: { p: Sample }) {
  const rows = [
    ['Divergence', '60s · YES mid − BTC model', p.gap, signed(p.gap.value) + ' pp'],
    ['Target distance', 'Until close · 55% annual', p.distance, signed(p.distance.value) + ' σ'],
    ['Realized distance', 'Prior 5m · BRTI', p.realized, signed(p.realized.value) + ' σ'],
    ['Required average', 'Final minute · BRTI', p.closing, usd(p.closing.value)],
    ['Taker flow', '60s · Kalshi contracts', p.flow, signed(p.flow.value)],
    ['Bid / ask spread', 'At cutoff · Kalshi book', p.spread, usd(p.spread.value)],
    ['Anchored VWAP', 'Since open · Coinbase', p.vwap, usd(p.vwap.value)],
  ] as const;
  return (
    <div className="sr-details">
      <h3>Indicator details</h3>
      {rows.map(([name, source, f, value]) => (
        <div key={name}>
          <span>
            {name}
            <small>{source}</small>
          </span>
          {f.value === null ? <em>{f.why}</em> : <b>{value}</b>}
        </div>
      ))}
      <div>
        <span>
          Five-contract asks<small>At cutoff · Kalshi depth</small>
        </span>
        <b>
          YES {usd(p.yesAsk)}
          <br />
          NO {usd(p.noAsk)}
        </b>
      </div>
    </div>
  );
}

function Comparisons({ data }: { data: Research }) {
  return (
    <div className="sr-results">
      <h3>
        Matched comparisons{' '}
        <small>{data.synthetic ? 'Synthetic only' : 'Reported outcomes'} · UTC cutoff</small>
      </h3>
      <div role="region" aria-label="Scroll matched comparisons" tabIndex={0}>
        <table aria-label="Matched comparisons">
          <thead>
            <tr>
              {[
                'Model',
                'Min left',
                'Basis',
                'Contracts',
                'Missing',
                'Brier',
                'Calibration error',
                'Net after costs',
                'Drawdown',
                'Brier Δ interval',
              ].map((h) => (
                <th key={h} scope="col">
                  {h}
                </th>
              ))}
            </tr>
          </thead>
          <tbody>
            {data.comparisons.map((c, i) => (
              <tr key={i}>
                <td>{c.model}</td>
                <td>{c.band}</td>
                <td>{c.basis}</td>
                <td>{fmt(c.contracts, 0)}</td>
                <td>{pct(c.missing)}</td>
                <td>{fmt(c.brier, 4)}</td>
                <td>{pct(c.calibration)}</td>
                <td>{usd(c.net)}</td>
                <td>{usd(c.drawdown)}</td>
                <td>{c.low === null || c.high === null ? '—' : fmt(c.low, 4) + ' to ' + fmt(c.high, 4)}</td>
              </tr>
            ))}
          </tbody>
        </table>
      </div>
      {!data.comparisons.length && <p>Pending · No matched settlement or early exit results available.</p>}
    </div>
  );
}

type Props = {
  clock: number;
  active: RawDecisionReport | null;
  mode: 'connected' | 'demo' | 'replay';
  rows: RawDecisionReport[];
  replay?: Research;
  synthetic: boolean;
};
function Body({ clock, active, mode, rows, replay, synthetic }: Props) {
  const [response, setResponse] = useState<Research | null>(null);
  const [failed, setFailed] = useState(false);
  useEffect(() => {
    if (mode !== 'connected') return;
    const controller = new AbortController();
    let timer: number;
    async function refresh() {
      try {
        const res = await fetch('/api/bridge/research', {
          cache: 'no-store',
          signal: AbortSignal.any([controller.signal, AbortSignal.timeout(8000)]),
        });
        if (!res.ok) throw Error();
        const data: Research = await res.json();
        if (!controller.signal.aborted) {
          setResponse(data);
          setFailed(false);
        }
      } catch {
        if (!controller.signal.aborted) {
          setFailed(true);
          setResponse(null);
        }
      }
      if (!controller.signal.aborted) timer = window.setTimeout(refresh, 5000);
    }
    void refresh();
    return () => {
      controller.abort();
      window.clearTimeout(timer);
    };
  }, [mode]);
  const source = mode === 'connected' ? response : synthetic ? demoResearch(rows) : replay;
  const data = visibleResearch(source ?? empty, active, clock);
  const p = data.samples.at(-1);
  const status = failed
    ? 'Disconnected · Retrying'
    : !p
      ? mode === 'connected' && !source
        ? 'Loading…'
        : 'No matching observations'
      : clock - Math.min(p.at, p.indexTime ?? p.at, p.bookTime ?? p.at) > 30000
        ? 'Delayed · Last observation'
        : p.status;
  return (
    <>
      <div className="sr-heading">
        <strong>{active?.contract_ticker ?? 'No active contract'}</strong>
        <span>
          {mode === 'replay' ? 'Replay' : mode === 'demo' ? 'Demo' : 'Connected'} ·{' '}
          {data.synthetic ? 'Synthetic' : mode === 'replay' ? 'Imported' : 'Local export'}
        </span>
        <span role="status" className={status === 'Current' ? 'sr-ok' : 'sr-warn'}>
          {status}
        </span>
        <span>Cutoff {new Date(clock).toISOString().slice(0, 19).replace('T', ' ')} UTC</span>
      </div>
      {p ? (
        <>
          <div className="sr-metrics">
            {Object.entries({
              'Time left': Math.ceil((p.close - clock) / 1000) + 's',
              Target: usd(p.target),
              [data.synthetic
                ? 'Synthetic index'
                : mode === 'replay'
                  ? 'Imported index'
                  : 'BRTI · reported verified']: usd(p.index),
              'Index / book age': age(p.indexTime, clock) + ' / ' + age(p.bookTime, clock),
              'Paired samples':
                data.samples.filter((s) => s.status === 'Current').length + ' / ' + data.samples.length,
              'Closing grid':
                p.scheduled === null ? 'Unknown' : fmt(p.observed, 0) + ' / ' + fmt(p.scheduled, 0),
            }).map(([k, v]) => (
              <div key={k}>
                {k}
                <b>{v}</b>
              </div>
            ))}
          </div>
          <p className="sr-note">
            As of {utc(p.at)} UTC ·{' '}
            {p.gap.value !== null && p.marketMove !== null && p.modelMove !== null
              ? 'YES mid ' +
                signed(p.marketMove) +
                ' pp · BTC model ' +
                signed(p.modelMove) +
                ' pp · Gap ' +
                signed(p.gap.value) +
                ' pp'
              : '60s divergence unavailable · ' + (p.gap.why || 'Changes missing')}{' '}
            {p.flow.value === null ? ' · Flow unavailable · ' + p.flow.why : ''}
          </p>
          <div className="sr-body">
            <Plots points={data.samples} />
            <Details p={p} />
          </div>
        </>
      ) : (
        <p className="sr-note">
          {failed
            ? 'Research feed unavailable. Last values cleared.'
            : 'Waiting for observations matching this ticker, target and clock.'}
        </p>
      )}
      <Comparisons data={data} />
    </>
  );
}

export function SignalResearch(props: Props) {
  const [open, setOpen] = useState(false);
  return (
    <section aria-label="Signal Research" className="research">
      <button type="button" aria-expanded={open} onClick={() => setOpen(!open)}>
        <Activity size={17} aria-hidden="true" />
        Signal Research <span>Read only</span>
        <ChevronDown size={16} aria-hidden="true" />
      </button>
      {open && <Body key={props.mode + props.active?.contract_ticker} {...props} />}
    </section>
  );
}
