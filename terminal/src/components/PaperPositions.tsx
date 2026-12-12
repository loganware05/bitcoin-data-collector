import { formatQuoteCents, formatSignedPnlUsd, formatUsd } from '../domain/format';
import type { PaperPosition, PaperSnapshot } from '../domain/paper';

const utc = (ms: number) => new Date(ms).toISOString().slice(5, 19).replace('T', ' ');
const state = (p: PaperPosition, now: number) => !p.quantity ? 'No fill' : p.settlement ?
  'Settled' : p.closeMs <= now ? 'Pending' : 'Open';

export function PaperPositions({ paper, now }: { paper: PaperSnapshot; now: number }) {
  const { positions } = paper;
  const count = (label: string) => positions.filter(p => state(p, now) === label).length;
  return <section aria-label="Paper tracker" className="min-w-0 rounded border border-[#26384A] bg-[#0B1016] text-xs text-[#ADC0D5] lg:col-span-2">
    <div className="flex flex-wrap justify-between items-center gap-2 px-3 py-3">
      <div>
        <h3 className="font-semibold text-white">Automated paper tracker</h3>
        <p className="mt-1" role="status">{paper.message} {paper.checkedMs && '· ' + utc(paper.checkedMs) + ' UTC'}</p>
      </div>
      <dl className="flex flex-wrap gap-4">
        {['Open', 'Pending', 'Settled', 'No fill'].map(label =>
          <div key={label} className="flex gap-2 items-center">
            <dt>{label}</dt><dd className="font-mono-tabular text-sm text-white">{count(label)}</dd>
          </div>)}
      </dl>
    </div>
    {positions.length ? <div className="max-h-64 overflow-auto" role="region" aria-label="Simulated fills and settlements" tabIndex={0}>
      <ul className="divide-y divide-[#1F2D3D] sm:hidden">
        {positions.map(p => <li key={p.ticker} className="space-y-1 px-3 py-2 text-[11px] font-mono-tabular">
          <div className="flex justify-between gap-2 text-white">
            <strong className="break-all">{p.ticker}</strong>
            <strong>{p.settlement ? formatSignedPnlUsd(p.settlement.net) : state(p, now)}</strong>
          </div>
          <div className="flex flex-wrap justify-between gap-1">
            <span>{p.side} · {p.quantity} / 5 {p.quantity > 0 && 'at ' + formatQuoteCents(p.price)}</span>
            <span>{p.settlement ? 'Settled ' + p.settlement.result : p.reason}</span>
          </div>
          <div>Close {utc(p.closeMs)} UTC · Costs {formatUsd(p.fees + p.slippage, 4)}</div>
          {p.settlement && <div>Settlement BTC {formatUsd(p.settlement.settlementPrice)}</div>}
          {state(p, now) === 'Pending' && p.nextCheckMs > now && <div>Retry {utc(p.nextCheckMs)} UTC</div>}
        </li>)}
      </ul>
      <table className="hidden sm:table w-full whitespace-nowrap text-right text-[11px] font-mono-tabular">
        <thead className="sticky top-0 bg-[#16202C]"><tr>
          {['Book UTC', 'Contract', 'Side', 'Qty', 'Entry', 'Fees + slip', 'Status', 'Close UTC', 'Result', 'Settlement BTC', 'Net P&L'].map(title =>
            <th key={title} className="px-3 py-2 font-medium first:text-left">{title}</th>)}
        </tr></thead>
        <tbody>{positions.map(p => {
          const status = state(p, now);
          return <tr key={p.ticker} className="border-b border-[#1F2D3D]">
            <td className="px-3 py-2 text-left">{utc(p.receivedMs)}</td>
            <td className="px-3 text-white">{p.ticker}</td>
            <td className={p.side === 'YES' ? 'text-[#35D3BA]' : 'text-[#FF8989]'}>{p.side}</td>
            <td className="px-3">{p.quantity} / 5</td>
            <td className="px-3">{p.quantity ? formatQuoteCents(p.price) : '—'}</td>
            <td className="px-3">{p.quantity ? formatUsd(p.fees + p.slippage, 4) : '—'}</td>
            <td className="px-3">{status}{p.reason !== 'filled' && ' · ' + p.reason}
              {status === 'Pending' && p.nextCheckMs > now && ' · retry ' + utc(p.nextCheckMs).slice(6)}</td>
            <td className="px-3">{utc(p.closeMs)}</td>
            <td className="px-3">{p.settlement?.result ?? '—'}</td>
            <td className="px-3">{p.settlement ? formatUsd(p.settlement.settlementPrice) : '—'}</td>
            <td className="px-3 text-white">{p.settlement ? formatSignedPnlUsd(p.settlement.net) : '—'}</td>
          </tr>;
        })}</tbody>
      </table>
    </div> : <p className="border-y border-[#1F2D3D] p-3">No paper attempts yet. The tracker waits for a qualifying signal and fresh depth.</p>}
    <p className="px-3 py-2 text-[11px]">Simulated at displayed size · Up to 5 contracts per window · Pending positions await final Kalshi results · Last 200 attempts</p>
  </section>;
}
