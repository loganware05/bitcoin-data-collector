import { Clock3 } from 'lucide-react';
import { useEffect, useState } from 'react';

type Summary = {
  state: 'Checking' | 'Healthy' | 'Degraded' | 'Paused' | 'Ended';
  sources: number; age: number | null; reason: string | null; retry: number | null;
  validMs: number; received: number;
};

export function ResearchClock() {
  const [data, setData] = useState<Summary | null>(null);
  const [now, setNow] = useState(Date.now);
  useEffect(() => {
    let request: AbortController | undefined;
    async function refresh() {
      request?.abort();
      if (document.hidden) { setData(null); return; }
      const controller = request = new AbortController();
      const received = Date.now();
      try {
        const response = await fetch('/api/bridge/research-clock', {
          signal: AbortSignal.any([controller.signal, AbortSignal.timeout(6000)]), cache: 'no-store',
        });
        if (!response.ok) throw Error();
        const summary = await response.json();
        if (!controller.signal.aborted) { setNow(Date.now()); setData({ ...summary, received }); }
      } catch { if (!controller.signal.aborted) setData(null); }
    }
    void refresh();
    const timer = window.setInterval(refresh, 10000);
    const tick = window.setInterval(() => setNow(Date.now()), 1000);
    document.addEventListener('visibilitychange', refresh);
    return () => {
      request?.abort(); clearInterval(timer); clearInterval(tick);
      document.removeEventListener('visibilitychange', refresh);
    };
  }, []);
  const elapsed = data ? (now - data.received) / 1000 : 0;
  const live = data && elapsed >= 0 && elapsed * 1000 < data.validMs ? data : null;
  const state = live?.state ?? 'Unavailable';
  const tone = state === 'Healthy' ? 'text-teal-300' : state === 'Checking' || state === 'Ended' ? 'text-slate-200' : 'text-amber-300';
  return <section aria-label="Research clock" className="flex flex-wrap items-center gap-x-4 gap-y-1 px-4 py-2 bg-[#111923] text-xs text-slate-300">
    <span role="status" className={'inline-flex items-center gap-2 font-semibold ' + tone}>
      <Clock3 size={15} aria-hidden="true" />Research clock · {state}
    </span>
    {live && <>
      <span>{live.sources}/3 sources · {live.age === null ? 'No trusted sample' : 'Last good check ' + Math.floor(live.age + elapsed) + 's ago'}</span>
      {live.reason && <span>{live.reason}</span>}
      {live.retry !== null && <span>Next check in {Math.max(0, Math.ceil(live.retry - elapsed))}s</span>}
    </>}
  </section>;
}
