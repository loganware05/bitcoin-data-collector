export const arms = ['original', 'timed', 'cap'] as const;
export type Arm = typeof arms[number];
export const strategies = {
  original: 'Original momentum',
  timed: '3–8 minutes left',
  cap: 'Signal-price cap',
} as const;

export const phases = ['Armed', 'Observing', 'Awaiting settlement', 'Stopped', 'Complete', 'Closed with pending outcomes'] as const;
export type Phase = typeof phases[number];
export const windowMs = 900_000;

export interface ExperimentTrade {
  arm: Arm;
  ticker: string;
  open: number;
  signal: number;
  side: 'yes' | 'no';
  ask: number;
  status: 'waiting' | 'missed' | 'open' | 'closed';
  reason: string;
  price: number | null;
  fee: number | null;
  outcome: 'yes' | 'no' | null;
  settled: number | null;
  net: number | null;
}

export function summarize(trades: ExperimentTrade[]) {
  const closed = trades.filter(t => t.status === 'closed');
  const count = (status: ExperimentTrade['status']) => trades.filter(t => t.status === status).length;
  return {
    signals: trades.length,
    waiting: count('waiting'),
    missed: count('missed'),
    open: count('open'),
    closed: closed.length,
    correct: closed.filter(t => t.side === t.outcome).length,
    wins: closed.filter(t => t.net! > 0).length,
    losses: closed.filter(t => t.net! < 0).length,
    net: closed.length ? Number(closed.reduce((sum, t) => sum + t.net!, 0).toFixed(8)) : null,
  };
}

export interface Experiment {
  phase: Phase;
  updated: number;
  start: number;
  end: number;
  completed: number;
  missing: number;
  limited: number;
  lastSample: number | null;
  summary: Record<Arm, ReturnType<typeof summarize>>;
  trades: ExperimentTrade[];
}

export function experimentHealth(run: Experiment, now: number) {
  if (run.phase !== 'Observing' && run.phase !== 'Armed' && run.phase !== 'Awaiting settlement') return run.phase;
  if (now - run.updated > 90_000) return 'Worker delayed';
  if (run.phase === 'Observing') {
    if (run.lastSample === null && now - run.start <= 90_000) return 'Awaiting first sample';
    if (run.lastSample === null || now - run.lastSample > 90_000) return 'Feed delayed';
  }
  return run.phase;
}

// Align by verified settlement time. Keep absent series blank until their first close.
export function netHistory(trades: ExperimentTrade[]) {
  const points: { time: number; totals: Record<Arm, number | null> }[] = [];
  const totals: Record<Arm, number | null> = { original: null, timed: null, cap: null };
  const closed = trades.filter(t => t.status === 'closed').sort((a, b) => a.settled! - b.settled!);
  for (const t of closed) {
    totals[t.arm] = Number(((totals[t.arm] ?? 0) + t.net!).toFixed(8));
    if (points.at(-1)?.time === t.settled) points.pop();
    points.push({ time: t.settled!, totals: { ...totals } });
  }
  return points;
}
