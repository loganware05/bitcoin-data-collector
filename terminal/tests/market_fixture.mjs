// Test-only preload. No market requests leave the production server during browser tests.
const now = Date.now();
const ticker = 'KXBTC15M-26NOV141530-T65586.65';
function price(i) {
  return 65515 + 1.16 * i + 19 * Math.sin(i / 4) + 6 * Math.sin(i * 1.7);
}

globalThis.fetch = async input => {
  const url = new URL(input);
  if (url.pathname.endsWith('/candles')) {
    return Response.json(Array.from({ length: 90 }, (_, i) => {
      const open = price(i), close = price(i + 1);
      return [now / 1000 - (90 - i) * 60, Math.min(open, close) - 3, Math.max(open, close) + 5,
        open, close, 1 + (i % 5) * 0.3];
    }));
  }
  if (url.pathname.endsWith('/orderbook')) {
    return Response.json({ orderbook_fp: {
      yes_dollars: [210, 550, 420, 230, 890, 515, 190, 320, 412, 822].map((size, i) => [(39 + i) / 100, size]),
      no_dollars: [540, 375, 125, 416, 249, 81, 1100, 625, 104, 320].map((size, i) => [(37 + i) / 100, size]),
    } });
  }
  if (url.pathname === '/products/BTC-USD/trades') {
    return Response.json([{ trade_id: 10, side: 'sell', size: '0.00003214', price: '65623.25',
      time: new Date(now - 1050).toISOString() }]);
  }
  if (url.searchParams.get('ticker') === ticker) {
    return Response.json({ trades: Array.from({ length: 18 }, (_, i) => ({
      trade_id: 't-' + i, created_time: new Date(now - 2500 - 4800 * i).toISOString(), ticker,
      count_fp: (i * 17.25 + 13) % 125, yes_price_dollars: 0.54, no_price_dollars: 0.46,
      taker_outcome_side: i % 3 ? 'yes' : 'no',
    })) });
  }
  throw new Error('Unknown provider');
};
