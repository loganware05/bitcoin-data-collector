import { useState } from 'react';
import { liquidityGrid } from '../domain/depth';
import type { TimedBook } from '../domain/types';

const time = (ms: number) => new Date(ms).toISOString().slice(11, 19);
const amount = new Intl.NumberFormat('en-US', { maximumFractionDigits: 4 });

export function LiquidityMap({ books, start }: { books: TimedBook[]; start: number }) {
  const [side, setSide] = useState<'yes' | 'no'>('yes');
  const [cursor, setCursor] = useState<{ x: number; y: number } | null>(null);
  const columns = liquidityGrid(books, start, side);
  const max = Math.max(0, ...columns.flatMap(c => c?.sizes ?? []));
  const color = side === 'yes' ? '#35D3BA' : '#FF8989';
  const last = columns.map(Boolean).lastIndexOf(true);
  const x = cursor?.x ?? Math.max(0, last);
  const column = columns[x];
  const y = cursor?.y ?? (column ? column.sizes.indexOf(Math.max(...column.sizes)) : 0);
  const description = time(column?.time ?? start + x * 15000) + ' UTC · ' + y * 5 + '–' + (y + 1) * 5 +
    '¢ · ' + (column ? amount.format(column.sizes[y]) + ' contracts' : 'No observation');

  return <section aria-label="Liquidity heatmap" className="min-w-0 rounded border border-[#1F2D3D] bg-[#111923] text-xs text-[#ADC0D5]">
    <div className="flex flex-wrap items-center justify-between gap-2 border-b border-[#1F2D3D] bg-[#0E151F] px-3 py-2">
      <h2 className="font-semibold text-white">Bid liquidity <span className="font-normal text-[#ADC0D5]">· {books.length} {books.length === 1 ? 'sample' : 'samples'}</span></h2>
      <div className="flex gap-1">{(['yes', 'no'] as const).map(s =>
        <button key={s} className="cursor-pointer rounded px-2 py-1 aria-pressed:bg-[#25374C] aria-pressed:text-white"
          aria-pressed={side === s} onClick={() => setSide(s)}>{s.toUpperCase()} bids</button>)}</div>
    </div>
    <div className="p-3">
      <div className="flex justify-between flex-wrap gap-1 mb-3 text-[11px]">
        <span>15s intervals · 5¢ bands</span>
        <span className="flex items-center gap-1">0 <span className="h-2 w-16 rounded-sm"
          style={{ background: 'linear-gradient(to right, #233244, ' + color + ')' }} />
          {amount.format(max)} contracts · log scale</span>
      </div>
      <div className="flex gap-2 text-[10px] font-mono-tabular">
        <div className="flex flex-col justify-between text-right pb-5">{[100, 75, 50, 25, 0].map(n => <span key={n}>{n}¢</span>)}</div>
        <div className="min-w-0 flex-1">
          <svg viewBox="0 0 60 20" preserveAspectRatio="none" aria-hidden="true"
            className="block h-48 w-full cursor-crosshair bg-[#080F18]"
            onPointerMove={event => {
              const box = event.currentTarget.getBoundingClientRect();
              setCursor({ x: Math.max(0, Math.min(59, Math.floor((event.clientX - box.left) * 60 / box.width))),
                y: Math.max(0, Math.min(19, 19 - Math.floor((event.clientY - box.top) * 20 / box.height))) });
            }}>
            {columns.map((col, i) => col && <g key={i}>
              <rect x={i} width="1" height="20" fill="#233244" />
              {col.sizes.map((size, j) => size > 0 && <rect key={j} x={i} y={19-j} width="1" height="1"
                fill={color} opacity={0.12 + 0.88 * Math.log1p(size) / Math.log1p(max)} />)}
            </g>)}
            {[5, 10, 15].map(n => <path key={n} d={'M0 ' + n + 'h60'} stroke="#ffffff25" strokeWidth=".06" />)}
            <rect x={x} y={19-y} width="1" height="1" fill="none" stroke="white" strokeWidth=".16" />
          </svg>
          <div className="mt-1 flex justify-between">{[0, 5, 10, 15].map(n =>
            <span key={n}>{time(start + n * 60000).slice(0, 5)}</span>)}</div>
        </div>
      </div>
      <div className="mt-3 flex flex-wrap items-center justify-between gap-2">
        <output className="font-mono-tabular text-white">{description}</output>
        <div className="flex gap-3">
          <label>Time <input aria-label="Inspect time interval" type="range" className="w-20 align-middle"
            min="0" max="59" value={x} onChange={e => setCursor({ x: Number(e.target.value), y })} /></label>
          <label>Price <input aria-label="Inspect price band" type="range" className="w-20 align-middle"
            min="0" max="19" value={y} onChange={e => setCursor({ x, y: Number(e.target.value) })} /></label>
        </div>
      </div>
      <p className="mt-2 text-[11px]">Last sample in each interval · Top 10 bids per side · Black gaps have no sample</p>
    </div>
  </section>;
}
