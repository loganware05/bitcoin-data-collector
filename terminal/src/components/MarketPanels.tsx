import { useState } from 'react';
import { formatQuoteCents, formatUsd } from '../domain/format';
import type { BidLevel, ContractBook, MarketSnapshot } from '../domain/types';

const quantity = new Intl.NumberFormat('en-US', { maximumFractionDigits: 8 });
const panel = 'min-w-0 overflow-hidden rounded border border-[#1F2D3D] bg-[#111923] text-xs';
const heading = 'flex flex-wrap items-center justify-between gap-2 px-3 py-2.5 border-b border-[#1F2D3D] bg-[#0E151F]';
const tab = 'cursor-pointer rounded px-2 py-1 text-[#98A9BC] aria-pressed:bg-[#25374C] aria-pressed:text-white';

export function bookState(book: ContractBook | null, clock: number) {
  if (!book) return 'Unavailable';
  if (clock - book.receivedAt > 15_000) return 'Stale';
  if (!book.yes.length && !book.no.length) return 'Empty';
  if (!book.yes.length || !book.no.length) return 'One-sided';
  if (book.yes[0].price + book.no[0].price >= 1) return 'Locked or crossed';
  return 'Two-sided';
}

function Ladder({ name, bids, opposite, max, color }: {
  name: string; bids: BidLevel[]; opposite?: BidLevel; max: number; color: string;
}) {
  return (
    <div className="min-w-0">
      <div className="flex flex-wrap justify-between gap-1 px-2 py-2 text-[11px]">
        <strong style={{ color }}>{name} bids</strong>
        <span className="text-[#A7B8CA]">Implied ask {opposite ? formatQuoteCents(1 - opposite.price) : '—'}</span>
      </div>
      <table aria-label={name + ' bid depth'} className="w-full font-mono-tabular text-[11px]">
        <thead className="text-[#98A9BC]"><tr>
          <th className="px-2 pb-1 text-left font-normal">Price</th>
          <th className="px-2 pb-1 text-right font-normal">Contracts</th>
        </tr></thead>
        <tbody>
          {bids.map(level => (
            <tr key={level.price} className="border-t border-[#111923]"
              style={{ background: 'linear-gradient(to right, ' + color + '30 ' + level.size / max * 100 + '%, transparent 0)' }}>
              <td className="px-2 py-1" style={{ color }}>{formatQuoteCents(level.price)}</td>
              <td className="px-2 py-1 text-right">{quantity.format(level.size)}</td>
            </tr>
          ))}
        </tbody>
      </table>
      {!bids.length && <p className="p-2 text-[#98A9BC]">No resting bids</p>}
    </div>
  );
}

export function MarketPanels({ market, clock, waiting, failed }: {
  market: MarketSnapshot | null; clock: number; waiting: boolean; failed: boolean;
}) {
  const [spot, setSpot] = useState(false);
  const book = market?.book ?? null;
  const prints = spot ? market?.spot : market?.contracts;
  const latestAge = prints?.length ? Math.max(0, Math.floor((clock - Date.parse(prints[0].timestamp)) / 1000)) : null;
  const message = waiting ? 'Awaiting an active contract' : failed ? 'Feed unavailable' : 'Loading market data…';
  return (
    <div className="grid grid-cols-1 gap-3 lg:grid-cols-2">
      <DepthPanel book={book} clock={clock} available={!!market} message={message} />
      <section aria-label="Public trade tape" className={panel}>
        <div className={heading}>
          <h2 className="font-semibold">Trade tape</h2>
          <div className="flex gap-1">
            <button className={tab} aria-pressed={!spot} onClick={() => setSpot(false)}>Kalshi</button>
            <button className={tab} aria-pressed={spot} onClick={() => setSpot(true)}>Coinbase BTC-USD</button>
          </div>
        </div>
        <div className="max-h-[278px] overflow-auto" tabIndex={0} role="region" aria-label="Recent prints">
          {prints?.length ? (
            <table className="w-full whitespace-nowrap text-right text-[11px] font-mono-tabular">
              <thead className="sticky top-0 bg-[#16202C] text-[#A7B8CA]">
                <tr>{['UTC', 'Taker', 'Price', spot ? 'BTC' : 'Contracts', spot ? 'Notional' : 'Premium'].map(title =>
                  <th key={title} className="px-2 py-1.5 font-medium first:text-left">{title}</th>)}</tr>
              </thead>
              <tbody>{prints.map(row => (
                <tr key={row.trade_id} className="border-t border-[#1F2D3D]">
                  <td className="px-2 py-1 text-left text-[#A7B8CA]">{row.timestamp.slice(11, 23)}</td>
                  <td className={row.side === 'YES' || row.side === 'BUY' ? 'text-[#35D3BA]' : 'text-[#FF8989]'}>{row.side}</td>
                  <td className="px-2">{spot ? formatUsd(row.price) : formatQuoteCents(row.price)}</td>
                  <td className="px-2">{quantity.format(row.quantity)}</td>
                  <td className="px-2">{row.quantity * row.price < 0.01 ? '<$0.01' : formatUsd(row.quantity * row.price)}</td>
                </tr>
              ))}</tbody>
            </table>
          ) : <p className="p-4 text-[#98A9BC]">{!market ? message : prints ? 'No recent trades' : 'Trade feed unavailable'}</p>}
        </div>
        <p className="border-t border-[#1F2D3D] px-3 py-2 text-[11px] text-[#98A9BC]">
          {latestAge !== null && 'Last trade ' + latestAge + 's ago · '}
          5s polling · Up to 200 prints · Gaps possible
        </p>
      </section>
    </div>
  );
}

export function DepthPanel({ book, clock, replay, available, message }: {
  book: ContractBook | null; clock: number; replay?: boolean; available: boolean; message: string;
}) {
  const state = bookState(book, clock);
  const valid = state === 'Two-sided' || state === 'One-sided';
  const max = Math.max(0, ...[...(book?.yes ?? []), ...(book?.no ?? [])].map(row => row.size));
  return (
      <section aria-label={replay ? 'Recorded order book' : 'Kalshi order book'} className={panel}>
        <div className={heading}>
          <h2 className="font-semibold">{replay ? 'Recorded depth' : 'Kalshi depth'}</h2>
          <span className={state === 'Two-sided' ? 'text-[#9BB1C7]' : 'text-[#FCD584]'}>
            {available ? state : message}
            {book && ' · Received ' + Math.max(0, Math.floor((clock - book.receivedAt) / 1000)) + 's ago'}
          </span>
        </div>
        {book && valid ? (
          <div className="grid grid-cols-2 divide-x divide-[#26384A]">
            <Ladder name="YES" bids={book.yes} opposite={book.no[0]} max={max} color="#35D3BA" />
            <Ladder name="NO" bids={book.no} opposite={book.yes[0]} max={max} color="#FF8989" />
          </div>
        ) : <p className="p-4 text-[#98A9BC]">{available ? 'No usable current depth.' : message}</p>}
        <p className="border-t border-[#1F2D3D] px-3 py-2 text-[11px] text-[#98A9BC]">
          Up to 10 levels per side · Bars compare resting size · {replay ? 'Recorded receipt time' : 'Receipt time on this computer'}
        </p>
      </section>
  );
}
