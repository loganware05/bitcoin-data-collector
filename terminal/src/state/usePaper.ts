import { useEffect, useState } from 'react';
import type { PaperSnapshot } from '../domain/paper';

export function usePaper(enabled: boolean) {
  const [snapshot, setSnapshot] = useState<PaperSnapshot | null>(null);
  const [failed, setFailed] = useState(false);
  useEffect(() => {
    setSnapshot(null);
    setFailed(false);
    if (!enabled) return;
    const controller = new AbortController();
    let timer: number;
    async function refresh() {
      try {
        const response = await fetch('/api/bridge/paper', {
          signal: AbortSignal.any([controller.signal, AbortSignal.timeout(8000)]),
        });
        if (!response.ok) throw new Error();
        const data: PaperSnapshot = await response.json();
        if (controller.signal.aborted) return;
        setSnapshot(data);
        setFailed(false);
      } catch {
        if (!controller.signal.aborted) {
          setFailed(true);
          setSnapshot(null);
        }
      } finally {
        if (!controller.signal.aborted) timer = window.setTimeout(refresh, 10_000);
      }
    }
    void refresh();
    return () => { controller.abort(); window.clearTimeout(timer); };
  }, [enabled]);
  return { paper: enabled ? snapshot : null, paperStatus: !enabled ? 'Tracker off' : failed ?
    'Tracker unavailable' : !snapshot?.checkedMs ? 'Tracker starting' :
      Date.now() - snapshot.checkedMs > 45_000 ? 'Tracker delayed' : snapshot.message };
}
