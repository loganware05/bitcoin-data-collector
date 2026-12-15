import { useEffect, useState } from 'react';
import type { Experiment } from '../domain/experiment';

// Mounted only while the local Connected experiment view or timed decision is visible.
export function useExperiment() {
  const [run, setRun] = useState<Experiment | null>(null);
  const [error, setError] = useState('');
  useEffect(() => {
    const controller = new AbortController();
    let timer: number;
    async function refresh() {
      try {
        const response = await fetch('/api/bridge/experiment', {
          cache: 'no-store',
          signal: AbortSignal.any([controller.signal, AbortSignal.timeout(8000)]),
        });
        if (response.status === 409) {
          if (!controller.signal.aborted) {
            setRun(null);
            setError('Multiple experiments found. Set BTC15_EXPERIMENT_DIR on the local server.');
          }
          return;
        }
        if (!response.ok) throw new Error();
        const snapshot: Experiment = await response.json();
        if (controller.signal.aborted) return;
        setRun(snapshot);
        setError('');
      } catch {
        if (!controller.signal.aborted) setError('Experiment unavailable. Retrying in 10 seconds.');
      } finally {
        if (!controller.signal.aborted) timer = window.setTimeout(refresh, 10_000);
      }
    }
    void refresh();
    return () => { controller.abort(); window.clearTimeout(timer); };
  }, []);
  return { run, error };
}
