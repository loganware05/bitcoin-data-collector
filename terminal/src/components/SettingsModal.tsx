import { useEffect, useRef } from 'react';
import { CheckCircle2, Lock, Server, X } from 'lucide-react';
import type { BridgeStatusResponse, TerminalSettings } from '../domain/types';

interface SettingsModalProps {
  open: boolean;
  onClose: () => void;
  settings: TerminalSettings;
  onChangeSettings: (next: TerminalSettings) => void;
  bridgeStatus: BridgeStatusResponse;
}

export function SettingsModal({
  open,
  onClose,
  settings,
  onChangeSettings,
  bridgeStatus,
}: SettingsModalProps) {
  const dialog = useRef<HTMLDialogElement>(null);
  useEffect(() => {
    const node = dialog.current;
    if (!open || !node) return;
    node.showModal();
    return () => node.close();
  }, [open]);
  if (!open) return null;

  return (
    <dialog
      ref={dialog}
      onCancel={onClose}
      aria-modal="true"
      aria-labelledby="settings-modal-title"
      className="m-auto w-full max-w-none h-full max-h-none flex items-center justify-center bg-black/75 text-[#E8EEF5] p-4"
      onClick={onClose}
    >
      <div
        className="w-full max-w-xl max-h-[85vh] bg-[#111923] border border-[#2C3E52] rounded flex flex-col overflow-hidden"
        onClick={(e) => e.stopPropagation()}
      >
        <div className="px-4 py-3 border-b border-[#1F2D3D] flex items-center justify-between gap-3">
          <div>
            <h2 id="settings-modal-title" className="text-sm font-semibold text-[#E8EEF5]">
              Terminal Settings &amp; Read-Only Bridge Status
            </h2>
            <p className="text-[11.5px] text-[#98A9BC] mt-0.5">
              All modes are permanently paper-only. No execution, wallet, or broker actions exist.
            </p>
          </div>
          <button
            type="button"
            onClick={onClose}
            aria-label="Close settings modal"
            className="p-1.5 text-[#98A9BC] hover:text-[#E8EEF5] hover:bg-[#16202C] rounded cursor-pointer"
          >
            <X className="w-4 h-4" />
          </button>
        </div>

        <div className="p-4 overflow-y-auto space-y-4 text-xs">
          {/* Connected Read-Only Bridge Status */}
          <div className="bg-[#0B1016] border border-[#182330] rounded-sm p-3 space-y-2">
            <div className="flex items-center justify-between gap-2">
              <div className="flex items-center gap-1.5 font-semibold text-[#E8EEF5]">
                <Server className="w-4 h-4 text-[#3B82F6]" aria-hidden="true" />
                Connected read-only mode
              </div>
              <span
                data-testid="bridge-status-label"
                className={`inline-flex items-center gap-1 font-mono-tabular text-[11px] font-semibold ${
                  bridgeStatus.enabled ? 'text-[#14B8A6]' : 'text-[#F59E0B]'
                }`}
              >
                {bridgeStatus.enabled ? (
                  <>
                    <CheckCircle2 className="w-3.5 h-3.5" aria-hidden="true" />
                    Enabled
                  </>
                ) : (
                  <>
                    <Lock className="w-3.5 h-3.5" aria-hidden="true" />
                    Disabled
                  </>
                )}
              </span>
            </div>

            <p data-testid="bridge-status-reason" className="text-[#CBD5E1] leading-snug">
              {bridgeStatus.reason}
            </p>

            {bridgeStatus.localCollector && bridgeStatus.allowedEndpoints.includes('/paper') && (
              <p className="text-[#ADC0D5]">
                The local server tracks simulated fills every 10 seconds, even with the browser closed.
                Paper results use a private local ledger. Stop the server or start it with BTC15_PAPER_TRACKER=0 to pause tracking.
              </p>
            )}
            {!bridgeStatus.localCollector && <div className="border-t border-[#182330] pt-2 space-y-1 text-[11px] text-[#98A9BC]">
              <div className="font-semibold text-[#E8EEF5]">
                Server-only AI Studio Secrets required (never stored in browser):
              </div>
              <ul className="list-disc pl-4 space-y-0.5 font-mono-tabular">
                <li>BTC_BRIDGE_URL — Trusted public HTTPS origin of your external FastAPI bridge</li>
                <li>BTC_BRIDGE_TOKEN — Optional server-side Bearer token</li>
                <li>
                  BTC_BRIDGE_ENABLE_SHARED_PREVIEW=true — Only if shared preview access is protected
                </li>
              </ul>
              <div className="pt-1 font-semibold text-[#E8EEF5]">
                Fixed read-only upstream GET contract (proposed new integration):
              </div>
              <div className="font-mono-tabular text-[#6C7F94]">
                {bridgeStatus.allowedEndpoints.join(' · ')}
              </div>
              <p className="text-[11px] text-[#6C7F94] pt-1">
                Private IPs, localhost, HTTP URLs, redirects, arbitrary paths, and execution-enabled
                reports are strictly blocked by the Node.js proxy.
              </p>
            </div>}
          </div>

          {/* Freshness & Polling Configuration */}
          <div className="space-y-3">
            <h3 className="text-xs font-semibold text-[#E8EEF5]">
              Per-feed freshness policies (source timestamp age)
            </h3>

            <div className="grid grid-cols-1 sm:grid-cols-2 gap-3">
              <label className="block space-y-1">
                <span className="text-[#98A9BC]">Decision timeout (seconds)</span>
                <input
                  type="number"
                  min={5}
                  max={300}
                  value={settings.decisionTimeoutSeconds}
                  onChange={(e) =>
                    onChangeSettings({
                      ...settings,
                      decisionTimeoutSeconds: Math.max(5, Number(e.target.value) || 30),
                    })
                  }
                  className="w-full px-2.5 py-1.5 font-mono-tabular bg-[#0B1016] border border-[#1F2D3D] rounded-sm text-[#E8EEF5]"
                />
                <span className="block text-[10.5px] text-[#6C7F94]">
                  Default 30s for a 10–15s monitor cadence.
                </span>
              </label>

              <label className="block space-y-1">
                <span className="text-[#98A9BC]">Candle freshness limit (seconds)</span>
                <input
                  type="number"
                  min={30}
                  max={600}
                  value={settings.candleTimeoutSeconds}
                  onChange={(e) =>
                    onChangeSettings({
                      ...settings,
                      candleTimeoutSeconds: Math.max(30, Number(e.target.value) || 120),
                    })
                  }
                  className="w-full px-2.5 py-1.5 font-mono-tabular bg-[#0B1016] border border-[#1F2D3D] rounded-sm text-[#E8EEF5]"
                />
                <span className="block text-[10.5px] text-[#6C7F94]">
                  Separate policy for 1m candle stream.
                </span>
              </label>

              <label className="block space-y-1">
                <span className="text-[#98A9BC]">Trade quiet window (seconds)</span>
                <input
                  type="number"
                  min={30}
                  max={900}
                  value={settings.tradeInactivitySeconds}
                  onChange={(e) =>
                    onChangeSettings({
                      ...settings,
                      tradeInactivitySeconds: Math.max(30, Number(e.target.value) || 300),
                    })
                  }
                  className="w-full px-2.5 py-1.5 font-mono-tabular bg-[#0B1016] border border-[#1F2D3D] rounded-sm text-[#E8EEF5]"
                />
                <span className="block text-[10.5px] text-[#6C7F94]">
                  An inactive tape alone is not treated as disconnected.
                </span>
              </label>

              <label className="block space-y-1">
                <span className="text-[#98A9BC]">Bridge poll cadence (seconds)</span>
                <input
                  type="number"
                  min={5}
                  max={60}
                  value={settings.pollIntervalSeconds}
                  onChange={(e) =>
                    onChangeSettings({
                      ...settings,
                      pollIntervalSeconds: Math.max(5, Number(e.target.value) || 10),
                    })
                  }
                  className="w-full px-2.5 py-1.5 font-mono-tabular bg-[#0B1016] border border-[#1F2D3D] rounded-sm text-[#E8EEF5]"
                />
                <span className="block text-[10.5px] text-[#6C7F94]">
                  Applies exponential backoff on errors.
                </span>
              </label>
            </div>
          </div>
        </div>

        <div className="px-4 py-2.5 border-t border-[#1F2D3D] bg-[#0E151F] flex justify-end">
          <button
            type="button"
            onClick={onClose}
            className="px-3.5 py-1.5 text-xs font-semibold bg-[#1D2B3B] hover:bg-[#27394F] text-[#E8EEF5] border border-[#334861] rounded-sm cursor-pointer"
          >
            Done
          </button>
        </div>
      </div>
    </dialog>
  );
}
