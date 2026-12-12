import { AlertTriangle, CheckCircle2, Settings, ShieldAlert, WifiOff } from 'lucide-react';
import type { AppView, DataMode, RecordProvenance } from '../domain/types';

interface HeaderProps {
  view: AppView;
  onChangeView: (v: AppView) => void;
  dataMode: DataMode;
  onChangeDataMode: (m: DataMode) => void;
  provenance: RecordProvenance;
  healthSummary: {
    status: 'healthy' | 'stale' | 'degraded' | 'disconnected';
    label: string;
  };
  onOpenSettings: () => void;
}

export function Header({
  view,
  onChangeView,
  dataMode,
  onChangeDataMode,
  provenance,
  healthSummary,
  onOpenSettings,
}: HeaderProps) {
  const HealthIcon =
    healthSummary.status === 'healthy'
      ? CheckCircle2
      : healthSummary.status === 'disconnected'
        ? WifiOff
        : AlertTriangle;

  const healthTone =
    healthSummary.status === 'healthy'
      ? 'text-[#14B8A6]'
      : healthSummary.status === 'stale' || healthSummary.status === 'degraded'
        ? 'text-[#F59E0B]'
        : 'text-[#F06464]';

  return (
    <header className="shrink-0 bg-[#111923] border-b border-[#1F2D3D]">
      {/* Primary 52px Bar */}
      <div className="h-[52px] px-3 sm:px-4 flex items-center justify-between gap-2 sm:gap-3">
        {/* Left: Geometric Wordmark + Desktop Nav */}
        <div className="flex items-center gap-4 sm:gap-5 min-w-0">
          <div className="flex items-center gap-2 shrink-0 select-none">
            <svg
              width="22"
              height="22"
              viewBox="0 0 24 24"
              fill="none"
              aria-hidden="true"
              className="shrink-0"
            >
              <rect
                x="1.5"
                y="1.5"
                width="21"
                height="21"
                rx="3"
                stroke="#3B82F6"
                strokeWidth="1.5"
                fill="#0B1016"
              />
              <path d="M7 16V8" stroke="#14B8A6" strokeWidth="2" strokeLinecap="square" />
              <path d="M12 17V10" stroke="#E8EEF5" strokeWidth="2" strokeLinecap="square" />
              <path d="M17 13V7" stroke="#F59E0B" strokeWidth="2" strokeLinecap="square" />
            </svg>
            <span className="font-mono-tabular text-[15px] font-semibold tracking-tight text-[#E8EEF5] whitespace-nowrap">
              BTC / 15
            </span>
          </div>

          <nav aria-label="Primary views" className="hidden sm:flex items-center gap-1 h-[52px]">
            <button
              type="button"
              onClick={() => onChangeView('terminal')}
              aria-current={view === 'terminal' ? 'page' : undefined}
              className={`relative h-full px-3 text-[13px] font-medium transition-colors whitespace-nowrap shrink-0 cursor-pointer ${
                view === 'terminal'
                  ? 'text-[#E8EEF5]'
                  : 'text-[#98A9BC] hover:text-[#E8EEF5]'
              }`}
            >
              Terminal
              {view === 'terminal' && (
                <span className="absolute bottom-0 left-2 right-2 h-[2px] bg-[#3B82F6]" />
              )}
            </button>
            <button
              type="button"
              onClick={() => onChangeView('replay')}
              aria-current={view === 'replay' ? 'page' : undefined}
              className={`relative h-full px-3 text-[13px] font-medium transition-colors whitespace-nowrap shrink-0 cursor-pointer ${
                view === 'replay'
                  ? 'text-[#E8EEF5]'
                  : 'text-[#98A9BC] hover:text-[#E8EEF5]'
              }`}
            >
              Replay
              {view === 'replay' && (
                <span className="absolute bottom-0 left-2 right-2 h-[2px] bg-[#3B82F6]" />
              )}
            </button>
          </nav>
        </div>

        {/* Right: Mode Selector, Health, Persistent Badges, Settings */}
        <div className="flex items-center gap-1.5 sm:gap-3 shrink-0">
          {view === 'terminal' && (
            <div
              role="group"
              aria-label="Data mode"
              className="hidden sm:flex items-center bg-[#0B1016] border border-[#1F2D3D] rounded p-0.5"
            >
              <button
                type="button"
                aria-pressed={dataMode === 'demo'} onClick={() => onChangeDataMode('demo')}
                className={`px-2.5 py-1 text-xs font-medium rounded-sm transition-colors whitespace-nowrap cursor-pointer ${
                  dataMode === 'demo'
                    ? 'bg-[#1D2B3B] text-[#E8EEF5]'
                    : 'text-[#98A9BC] hover:text-[#E8EEF5]'
                }`}
              >
                Demo
              </button>
              <button
                type="button"
                aria-pressed={dataMode === 'connected'} onClick={() => onChangeDataMode('connected')}
                className={`px-2.5 py-1 text-xs font-medium rounded-sm transition-colors whitespace-nowrap cursor-pointer ${
                  dataMode === 'connected'
                    ? 'bg-[#1D2B3B] text-[#E8EEF5]'
                    : 'text-[#98A9BC] hover:text-[#E8EEF5]'
                }`}
              >
                Connected
              </button>
            </div>
          )}

          <div
            className={`hidden md:flex items-center gap-1.5 text-xs font-medium whitespace-nowrap ${healthTone}`}
            aria-live="polite"
          >
            <HealthIcon className="w-3.5 h-3.5 shrink-0" aria-hidden="true" />
            <span>{healthSummary.label}</span>
          </div>

          {provenance === 'demo' && (
            <span
              data-testid="demo-badge"
              className="inline-flex items-center px-1.5 sm:px-2 py-0.5 text-[10.5px] sm:text-[11px] font-mono-tabular font-semibold tracking-wide bg-[#F59E0B]/15 text-[#F59E0B] border border-[#F59E0B]/40 rounded-sm whitespace-nowrap shrink-0"
            >
              DEMO
            </span>
          )}

          {provenance === 'imported' && (
            <span
              data-testid="imported-badge"
              className="inline-flex items-center px-1.5 sm:px-2 py-0.5 text-[10.5px] sm:text-[11px] font-mono-tabular font-semibold tracking-wide bg-[#3B82F6]/15 text-[#93C5FD] border border-[#3B82F6]/40 rounded-sm whitespace-nowrap shrink-0"
            >
              IMPORT
            </span>
          )}

          <span
            data-testid="paper-only-badge"
            className="inline-flex items-center gap-1 px-1.5 sm:px-2 py-0.5 text-[10.5px] sm:text-[11px] font-mono-tabular font-semibold tracking-wide bg-[#16202C] text-[#E8EEF5] border border-[#2C3E52] rounded-sm whitespace-nowrap shrink-0"
          >
            <ShieldAlert className="w-3 h-3 text-[#98A9BC]" aria-hidden="true" />
            PAPER ONLY
          </span>

          <button
            type="button"
            onClick={onOpenSettings}
            aria-label="Open settings and bridge configuration"
            className="p-1.5 rounded text-[#98A9BC] hover:text-[#E8EEF5] hover:bg-[#16202C] border border-transparent hover:border-[#1F2D3D] transition-colors cursor-pointer"
          >
            <Settings className="w-4 h-4" aria-hidden="true" />
          </button>
        </div>
      </div>

      {/* Mobile Sub-Navigation Row (<640px only, zero collisions) */}
      <div className="sm:hidden border-t border-[#182330] px-3 py-1.5 flex items-center justify-between gap-2 bg-[#0E151F]">
        <nav aria-label="Mobile views" className="flex items-center gap-1">
          <button
            type="button"
            onClick={() => onChangeView('terminal')}
            className={`px-2.5 py-1 text-xs font-medium rounded-sm whitespace-nowrap cursor-pointer ${
              view === 'terminal'
                ? 'bg-[#1D2B3B] text-[#E8EEF5]'
                : 'text-[#98A9BC]'
            }`}
          >
            Terminal
          </button>
          <button
            type="button"
            onClick={() => onChangeView('replay')}
            className={`px-2.5 py-1 text-xs font-medium rounded-sm whitespace-nowrap cursor-pointer ${
              view === 'replay'
                ? 'bg-[#1D2B3B] text-[#E8EEF5]'
                : 'text-[#98A9BC]'
            }`}
          >
            Replay
          </button>
        </nav>

        {view === 'terminal' ? (
          <div className="flex items-center bg-[#0B1016] border border-[#1F2D3D] rounded p-0.5">
            <button
              type="button"
              aria-pressed={dataMode === 'demo'} onClick={() => onChangeDataMode('demo')}
              className={`px-2 py-0.5 text-[11px] font-medium rounded-sm cursor-pointer ${
                dataMode === 'demo' ? 'bg-[#1D2B3B] text-[#E8EEF5]' : 'text-[#98A9BC]'
              }`}
            >
              Demo
            </button>
            <button
              type="button"
              aria-pressed={dataMode === 'connected'} onClick={() => onChangeDataMode('connected')}
              className={`px-2 py-0.5 text-[11px] font-medium rounded-sm cursor-pointer ${
                dataMode === 'connected' ? 'bg-[#1D2B3B] text-[#E8EEF5]' : 'text-[#98A9BC]'
              }`}
            >
              Connected
            </button>
          </div>
        ) : (
          <div className={`flex items-center gap-1 text-[11px] font-medium ${healthTone}`}>
            <HealthIcon className="w-3 h-3 shrink-0" aria-hidden="true" />
            <span>{healthSummary.label}</span>
          </div>
        )}
      </div>
    </header>
  );
}
