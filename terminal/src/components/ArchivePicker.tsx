import { useEffect, useState } from 'react';

export function ArchivePicker({ onLoad }: { onLoad: (name: string, content: string) => void }) {
  const [windows, setWindows] = useState<number[]>([]);
  const [selected, setSelected] = useState('');
  const [loading, setLoading] = useState(false);
  const [message, setMessage] = useState('Scanning local depth…');
  useEffect(() => {
    const controller = new AbortController();
    async function load() {
      try {
        const response = await fetch('/api/bridge/archive' + (selected ? '/' + selected : ''), {
          signal: AbortSignal.any([controller.signal, AbortSignal.timeout(60_000)]),
        });
        if (!response.ok) throw new Error();
        if (!selected) {
          const list: number[] = await response.json();
          if (controller.signal.aborted) return;
          setWindows(list);
          setMessage(list.length ? 'Completed windows · UTC' : 'No local depth files found');
        } else {
          const text = await response.text();
          if (controller.signal.aborted) return;
          onLoad('depth.json', text);
          setMessage('');
        }
      } catch {
        if (!controller.signal.aborted) setMessage(selected ? 'No usable pairs or archive busy. Try another window.' : 'Archive unavailable');
      } finally {
        if (!controller.signal.aborted) setLoading(false);
      }
    }
    void load();
    return () => controller.abort();
  }, [selected, onLoad]);
  return <div className="flex min-w-0 flex-wrap items-center gap-2 text-xs text-[#ADC0D5]">
    <label className="flex flex-wrap items-center gap-2">
      <strong className="text-[#E8EEF5]">Depth archive</strong>
      <select aria-label="Local depth window UTC" className="bg-[#0B1016] border border-[#334861] rounded px-2 py-1.5"
        value={selected} disabled={!windows.length || loading}
        onChange={event => { setLoading(true); setMessage('Matching books and decisions…'); setSelected(event.target.value); }}>
        <option value="">Choose window ({windows.length})</option>
        {windows.map(ms => <option key={ms} value={ms}>
          {new Date(ms).toISOString().slice(0, 16).replace('T', ' ')} – {new Date(ms + 900000).toISOString().slice(11, 16)}
        </option>)}
      </select>
    </label>
    <span role="status">{message}</span>
  </div>;
}
