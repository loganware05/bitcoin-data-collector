import { formatSignedPnlUsd, formatUsd } from '../domain/format';
import type { SessionPerformanceSummary } from '../domain/performance';

export function PaperHistory({ summary }: { summary: SessionPerformanceSummary }) {
  const { closes, wins, losses, flat, meanPnl, winRate } = summary;
  if (!closes.length) return <p role="status" className="py-2 text-xs text-[#ADC0D5]">
    No closed paper results at this time. {summary.provenance === 'connected'
      ? 'The monitor supplies decisions only. Import a bundle with outcomes in Replay.'
      : 'Results appear at contract close when the bundle includes paper outcomes.'}
  </p>;
  const values = [0, ...closes.map(row => row.cumulative)];
  const top = Math.max(...values), bottom = Math.min(...values);
  const y = (value: number) => top === bottom ? 50 : 6 + 88 * (top - value) / (top - bottom);
  const path = values.map((v, i) => (i ? 'H' + 500 * i / closes.length + 'V' : 'M0 ') + y(v)).join(' ');
  return <section aria-label="Closed paper history" className="space-y-2 text-[11px] text-[#ADC0D5]">
    <div className="flex flex-wrap justify-between gap-2 font-mono-tabular">
      <span>{wins} {wins === 1 ? 'win' : 'wins'} · {losses} {losses === 1 ? 'loss' : 'losses'} · {flat} flat</span>
      <span>Win rate <strong className="text-white">{winRate}%</strong></span>
      <span>Mean <strong className="text-white">{formatSignedPnlUsd(meanPnl)}</strong></span>
    </div>
    <figure className="rounded bg-[#111923] p-2">
      <figcaption className="flex justify-between gap-2">
        <strong className="text-white">Cumulative paper P&amp;L</strong>
        <span>By close · USD</span>
      </figcaption>
      <div className="flex gap-2 pt-1">
        <div className="flex flex-col justify-between font-mono-tabular">
          <span>{formatUsd(top)}</span><span>{formatUsd(bottom)}</span>
        </div>
        <svg aria-hidden="true" className="h-24 w-full min-w-0" viewBox="0 0 500 100" preserveAspectRatio="none">
          <path d={'M0 ' + y(0) + 'h500'} stroke="#8098B2" strokeDasharray="4 4" />
          <path d={path} stroke="#60C7FF" fill="none" vectorEffect="non-scaling-stroke" strokeWidth="2" />
        </svg>
      </div>
    </figure>
    <div tabIndex={0} role="region" aria-label="Paper outcomes by close" className="max-h-40 overflow-auto">
      <table className="w-full whitespace-nowrap font-mono-tabular text-right">
        <thead className="sticky top-0 bg-[#16202C]"><tr>{['Close UTC', 'Contract', 'Net', 'Total', 'Drawdown'].map(label =>
          <th key={label} className="p-1.5 first:text-left">{label}</th>)}</tr></thead>
        <tbody>{closes.map(row => <tr key={row.ticker}>
          <td className="p-1.5 text-left">{new Date(row.closeMs).toISOString().slice(0, 16).replace('T', ' ')}</td>
          <td className="p-1.5">{row.ticker}</td>
          <td className="p-1.5 text-white">{formatSignedPnlUsd(row.pnl)}</td>
          <td className="p-1.5">{formatSignedPnlUsd(row.cumulative)}</td>
          <td className="p-1.5">{formatUsd(row.drawdown)}</td>
        </tr>)}</tbody>
      </table>
    </div>
  </section>;
}
