import { MAX_IMPORT_BYTES } from '../domain/evidence';
import { useState, useRef, type ChangeEvent } from 'react';
import {
  AlertTriangle,
  Download,
  FastForward,
  FileUp,
  Pause,
  Play,
  Rewind,
  SkipForward,
  Trash2,
} from 'lucide-react';
import { formatUtcDateAndTime, formatUtcInterval } from '../domain/format';
import type { ImportValidationResult, ReplayBundle } from '../domain/types';
import type { ReplayWindowOption } from '../providers/replay';

interface ReplayBarProps {
  archive?: React.ReactNode;
  bundle: ReplayBundle;
  hasCustomImport: boolean;
  importStatus: ImportValidationResult | null;
  clockMs: number;
  minClockMs: number;
  maxClockMs: number;
  playing: boolean;
  speed: 1 | 5 | 15;
  windows: ReplayWindowOption[];
  activeTicker: string | null;
  onTogglePlay: () => void;
  onChangeSpeed: (speed: 1 | 5 | 15) => void;
  onScrub: (ms: number) => void;
  onStepSeconds: (deltaSec: number) => void;
  onSelectWindow: (ticker: string) => void;
  onJumpToDecision: () => void;
  onImportFile: (fileName: string, content: string, byteLength: number) => void;
  onClearImport: () => void;
  onExportWindow: () => void;
}

export function ReplayBar({
  archive,
  bundle,
  hasCustomImport,
  importStatus,
  clockMs,
  minClockMs,
  maxClockMs,
  playing,
  speed,
  windows,
  activeTicker,
  onTogglePlay,
  onChangeSpeed,
  onScrub,
  onStepSeconds,
  onSelectWindow,
  onJumpToDecision,
  onImportFile,
  onClearImport,
  onExportWindow,
}: ReplayBarProps) {
  const [fileError, setFileError] = useState('');
  const fileInputRef = useRef<HTMLInputElement | null>(null);

  const handleFileChange = async (e: ChangeEvent<HTMLInputElement>) => {
    const files = Array.from(e.target.files ?? []);
    e.target.value = '';
    if (!files.length) return;
    setFileError('');
    const size = files.reduce((total, file) => total + file.size, 0);
    const name = files.length === 1 ? files[0].name : 'monitor-ticks.json';
    if (size > MAX_IMPORT_BYTES) return onImportFile(name, '', size);
    if (files.length > 200 || (files.length > 1 && files.some(f => !/\.json$/i.test(f.name)))) {
      return setFileError('Select up to 200 JSON ticks or a single JSONL file.');
    }
    try {
      const texts = await Promise.all(files.map(file => file.text()));
      const content = files.length === 1 ? texts[0] : JSON.stringify(texts.map(text => JSON.parse(text)));
      onImportFile(name, content, size);
    } catch {
      setFileError('Could not read the selected JSON files. Check the file contents.');
    }
  };

  const spanMs = Math.max(1000, maxClockMs - minClockMs);

  return (
    <section
      aria-label="Replay controls and local file import"
      className="bg-[#111923] border-b border-[#1F2D3D] px-3 sm:px-4 py-2.5 space-y-2.5"
    >
      {/* Row 1: Playback Controls + Window Picker + Local Import/Export */}
      <div className="flex flex-wrap items-center justify-between gap-2.5">
        <div className="flex flex-wrap items-center gap-1.5">
          <button
            type="button"
            onClick={onTogglePlay}
            className="inline-flex items-center gap-1.5 px-2.5 py-1.5 text-xs font-semibold bg-[#1D2B3B] hover:bg-[#27394F] text-[#E8EEF5] border border-[#334861] rounded-sm transition-colors cursor-pointer"
          >
            {playing ? (
              <>
                <Pause className="w-3.5 h-3.5" aria-hidden="true" />
                Pause
              </>
            ) : (
              <>
                <Play className="w-3.5 h-3.5" aria-hidden="true" />
                Play
              </>
            )}
          </button>

          <button
            type="button"
            onClick={() => onStepSeconds(-15)}
            aria-label="Step backward 15 seconds"
            className="inline-flex items-center gap-1 px-2 py-1.5 text-xs bg-[#0B1016] hover:bg-[#16202C] text-[#98A9BC] hover:text-[#E8EEF5] border border-[#1F2D3D] rounded-sm cursor-pointer"
          >
            <Rewind className="w-3.5 h-3.5" aria-hidden="true" />
            -15s
          </button>

          <button
            type="button"
            onClick={() => onStepSeconds(15)}
            aria-label="Step forward 15 seconds"
            className="inline-flex items-center gap-1 px-2 py-1.5 text-xs bg-[#0B1016] hover:bg-[#16202C] text-[#98A9BC] hover:text-[#E8EEF5] border border-[#1F2D3D] rounded-sm cursor-pointer"
          >
            +15s
            <FastForward className="w-3.5 h-3.5" aria-hidden="true" />
          </button>

          <div
            role="group"
            aria-label="Replay playback speed"
            className="flex items-center bg-[#0B1016] border border-[#1F2D3D] rounded-sm p-0.5 ml-1"
          >
            {([1, 5, 15] as const).map((s) => (
              <button
                key={s}
                type="button"
                onClick={() => onChangeSpeed(s)}
                className={`px-2 py-1 text-[11px] font-mono-tabular font-medium rounded-sm transition-colors cursor-pointer ${
                  speed === s
                    ? 'bg-[#1D2B3B] text-[#E8EEF5]'
                    : 'text-[#98A9BC] hover:text-[#E8EEF5]'
                }`}
              >
                {s}×
              </button>
            ))}
          </div>

          <label className="flex items-center gap-1.5 ml-1 text-xs text-[#98A9BC]">
            <span className="sr-only">Select 15-minute window</span>
            <select
              aria-label="Select 15-minute replay window"
              value={activeTicker ?? ''}
              onChange={(e) => {
                if (e.target.value) onSelectWindow(e.target.value);
              }}
              className="max-w-[80vw] bg-[#0B1016] border border-[#1F2D3D] rounded-sm px-2 py-1.5 text-xs font-mono-tabular text-[#E8EEF5]"
            >
              <option value="" disabled>
                Select window ({windows.length})
              </option>
              {windows.map((w) => (
                <option key={w.contract_ticker} value={w.contract_ticker}>
                  {w.contract_ticker} ({formatUtcInterval(w.open_time_utc, w.close_time_utc)})
                </option>
              ))}
            </select>
          </label>

          <button
            type="button"
            onClick={onJumpToDecision}
            className="inline-flex items-center gap-1 px-2.5 py-1.5 text-xs font-medium bg-[#0B1016] hover:bg-[#16202C] text-[#E8EEF5] border border-[#1F2D3D] rounded-sm transition-colors whitespace-nowrap cursor-pointer"
          >
            <SkipForward className="w-3.5 h-3.5 text-[#3B82F6]" aria-hidden="true" />
            Jump to decision
          </button>
        </div>

        {/* Local Import / Example Bundle / Export */}
        <div className="flex flex-wrap items-center gap-1.5">
          <input
            ref={fileInputRef}
            type="file" multiple
            accept=".json,.jsonl,.ndjson"
            onChange={handleFileChange}
            className="hidden"
            data-testid="local-import-input"
          />
          <button
            type="button"
            onClick={() => fileInputRef.current?.click()}
            className="inline-flex items-center gap-1.5 px-2.5 py-1.5 text-xs font-semibold bg-[#16202C] hover:bg-[#1D2B3B] text-[#E8EEF5] border border-[#334861] rounded-sm transition-colors whitespace-nowrap cursor-pointer"
          >
            <FileUp className="w-3.5 h-3.5 text-[#3B82F6]" aria-hidden="true" />
            Import ticks / JSONL
          </button>

          <a
            href="/sample-kxbtc15m-bundle.json"
            download="sample-kxbtc15m-bundle.json"
            className="inline-flex items-center gap-1 px-2.5 py-1.5 text-xs font-medium bg-[#0B1016] hover:bg-[#16202C] text-[#98A9BC] hover:text-[#E8EEF5] border border-[#1F2D3D] rounded-sm transition-colors whitespace-nowrap"
          >
            <Download className="w-3.5 h-3.5" aria-hidden="true" />
            Example bundle
          </a>

          <button
            type="button"
            onClick={onExportWindow}
            className="inline-flex items-center gap-1 px-2.5 py-1.5 text-xs font-medium bg-[#0B1016] hover:bg-[#16202C] text-[#98A9BC] hover:text-[#E8EEF5] border border-[#1F2D3D] rounded-sm transition-colors whitespace-nowrap cursor-pointer"
          >
            <Download className="w-3.5 h-3.5" aria-hidden="true" />
            Export window
          </button>

          {hasCustomImport && (
            <button
              type="button"
              onClick={onClearImport}
              className="inline-flex items-center gap-1 px-2 py-1.5 text-xs font-medium bg-[#0B1016] hover:bg-[#F06464]/15 text-[#FCA5A5] border border-[#F06464]/35 rounded-sm transition-colors whitespace-nowrap cursor-pointer"
            >
              <Trash2 className="w-3.5 h-3.5" aria-hidden="true" />
              Clear import
            </button>
          )}
        </div>
      </div>

      {archive}
      {/* Row 2: Anti-Look-Ahead Scrubber */}
      <div className="flex flex-col sm:flex-row sm:items-center gap-2">
        <div className="flex items-center justify-between sm:justify-start gap-2 shrink-0 text-xs">
          <span className="text-[#98A9BC]">Replay clock:</span>
          <span
            data-testid="replay-clock-readout"
            className="font-mono-tabular font-semibold text-[#E8EEF5]"
          >
            {formatUtcDateAndTime(clockMs)}
          </span>
        </div>

        <input
          type="range"
          aria-label="Replay timeline scrubber (no look-ahead)"
          min={minClockMs}
          max={minClockMs + spanMs}
          step={1000}
          value={Math.max(minClockMs, Math.min(minClockMs + spanMs, clockMs))}
          onChange={(e) => onScrub(Number(e.target.value))}
          className="flex-1 accent-[#3B82F6] cursor-pointer"
        />

        <span className="text-[11px] text-[#9BB1C7] break-words">
          Zero look-ahead · {bundle.label}
        </span>
      </div>

      {fileError && <p role="alert" className="text-xs text-[#FDE68A]">{fileError}</p>}
      {/* Import Validation & Rejected Rows Feedback */}
      {importStatus && (importStatus.error || importStatus.rejectedRows.length > 0 || importStatus.warnings.length > 0) && (
        <div
          data-testid="import-status-banner"
          className={`px-2.5 py-2 rounded-sm border text-xs space-y-1 ${
            importStatus.error
              ? 'bg-[#F06464]/10 border-[#F06464]/40 text-[#FCA5A5]'
              : 'bg-[#F59E0B]/10 border-[#F59E0B]/35 text-[#FDE68A]'
          }`}
        >
          <div className="flex items-center gap-1.5 font-medium">
            <AlertTriangle className="w-3.5 h-3.5 shrink-0" aria-hidden="true" />
            {importStatus.error ? (
              <span>Import rejected: {importStatus.error}</span>
            ) : (
              <span>
                Import loaded: {importStatus.acceptedDecisions} decision(s),{' '}
                {importStatus.acceptedCandles} candle(s), {importStatus.acceptedTrades} trade(s) ·{' '}
                {importStatus.rejectedRows.length} rejected row(s).
              </span>
            )}
          </div>
          {importStatus.rejectedRows.slice(0, 3).map((r) => (
            <div key={`${r.index}-${r.reason}`} className="text-[11px] opacity-90 pl-5">
              Row {r.index}: {r.reason}
            </div>
          ))}
          {importStatus.warnings.map((w) => (
            <div key={w} className="text-[11px] opacity-90 pl-5">
              {w}
            </div>
          ))}
        </div>
      )}
    </section>
  );
}
