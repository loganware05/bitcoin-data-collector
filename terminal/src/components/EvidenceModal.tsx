import { useEffect, useRef } from 'react';
import { useState } from 'react';
import { Check, Copy, Download, ShieldAlert, X } from 'lucide-react';
import { formatUtcDateAndTime } from '../domain/format';
import type { EvaluatedDecision, RecordProvenance } from '../domain/types';

interface EvidenceModalProps {
  open: boolean;
  onClose: () => void;
  evaluated: EvaluatedDecision;
  provenance: RecordProvenance;
  clockMs: number;
  onExportWindow: () => void;
}

export function EvidenceModal({
  open,
  onClose,
  evaluated,
  provenance,
  clockMs,
  onExportWindow,
}: EvidenceModalProps) {
  const [copied, setCopied] = useState(false);

  const dialog = useRef<HTMLDialogElement>(null);
  useEffect(() => {
    const node = dialog.current;
    if (!open || !node) return;
    node.showModal();
    return () => node.close();
  }, [open]);
  if (!open) return null;

  const rawJson = JSON.stringify(evaluated.raw, null, 2);

  const handleCopy = async () => {
    try {
      await navigator.clipboard.writeText(rawJson);
      setCopied(true);
      window.setTimeout(() => setCopied(false), 1800);
    } catch {
      // Ignore clipboard failure in restricted iframes
    }
  };

  return (
    <dialog
      ref={dialog}
      onCancel={onClose}
      aria-modal="true"
      aria-labelledby="evidence-modal-title"
      className="m-auto w-full max-w-none h-full max-h-none flex items-center justify-center bg-black/75 text-[#E8EEF5] p-4"
      onClick={onClose}
    >
      <div
        className="w-full max-w-2xl max-h-[85vh] bg-[#111923] border border-[#2C3E52] rounded flex flex-col overflow-hidden"
        onClick={(e) => e.stopPropagation()}
      >
        <div className="px-4 py-3 border-b border-[#1F2D3D] flex items-center justify-between gap-3">
          <div>
            <h2 id="evidence-modal-title" className="text-sm font-semibold text-[#E8EEF5]">
              Evidence audit — {evaluated.raw?.contract_ticker ?? 'No active contract'}
            </h2>
            <p className="text-[11.5px] text-[#98A9BC] font-mono-tabular mt-0.5">
              Mode: {provenance} · Clock: {formatUtcDateAndTime(clockMs)} · Paper only
            </p>
          </div>
          <button
            type="button"
            onClick={onClose}
            aria-label="Close evidence audit modal"
            className="p-1.5 text-[#98A9BC] hover:text-[#E8EEF5] hover:bg-[#16202C] rounded cursor-pointer"
          >
            <X className="w-4 h-4" />
          </button>
        </div>

        <div className="p-4 overflow-y-auto space-y-4 text-xs">
          {/* Provenance & Eligibility Metadata */}
          <div className="grid grid-cols-1 sm:grid-cols-2 gap-3 bg-[#0B1016] border border-[#182330] rounded-sm p-3">
            <div>
              <div className="text-[11px] text-[#6C7F94]">Evidence eligibility</div>
              <div className="font-semibold text-[#E8EEF5] mt-0.5">
                {evaluated.eligibility.label}
              </div>
              <p className="text-[11px] text-[#98A9BC] mt-1 leading-snug">
                {evaluated.eligibility.detail}
              </p>
            </div>
            <div>
              <div className="text-[11px] text-[#6C7F94]">Engine source claim &amp; status</div>
              <div className="font-mono-tabular text-[#E8EEF5] mt-0.5">
                Claim: {evaluated.eligibility.engineSourceClaim}
              </div>
              <div className="font-mono-tabular text-[#98A9BC] mt-1">
                Raw rec: {evaluated.raw?.recommendation ?? 'None'} → Displayed:{' '}
                <span className="text-[#E8EEF5]">{evaluated.displayedRecommendation}</span>
              </div>
            </div>
          </div>

          {/* Suppression Diagnostics */}
          {evaluated.suppressionReasons.length > 0 && (
            <div className="bg-[#F59E0B]/10 border border-[#F59E0B]/40 rounded-sm p-3 space-y-1">
              <div className="flex items-center gap-1.5 font-semibold text-[#FBBF24]">
                <ShieldAlert className="w-4 h-4 shrink-0" aria-hidden="true" />
                Active suppression guardrails ({evaluated.suppressionReasons.length})
              </div>
              <ul className="list-disc pl-5 text-[#FDE68A] space-y-0.5">
                {evaluated.suppressionReasons.map((s) => (
                  <li key={s.code}>
                    <span className="font-mono-tabular">{s.code}</span>: {s.message}
                  </li>
                ))}
              </ul>
            </div>
          )}

          {/* Engine Drivers */}
          <div>
            <h3 className="text-[11.5px] font-semibold text-[#98A9BC] mb-1.5">Engine drivers</h3>
            {evaluated.raw?.drivers && evaluated.raw.drivers.length > 0 ? (
              <ul className="space-y-1 bg-[#0B1016] border border-[#182330] rounded-sm p-3 text-[#E8EEF5]">
                {evaluated.raw.drivers.map((driver) => (
                  <li key={driver} className="flex items-center gap-2">
                    <span className="text-[#3B82F6] font-mono-tabular">•</span>
                    <span>{driver}</span>
                  </li>
                ))}
              </ul>
            ) : (
              <div className="text-[#6C7F94]">No driver strings reported.</div>
            )}
          </div>

          {/* Unmodified Raw Decision JSON */}
          <div>
            <div className="flex items-center justify-between mb-1.5">
              <h3 className="text-[11.5px] font-semibold text-[#98A9BC]">
                Unmodified raw engine report JSON
              </h3>
              <button
                type="button"
                onClick={handleCopy}
                className="inline-flex items-center gap-1 px-2 py-1 text-[11px] bg-[#16202C] hover:bg-[#1D2B3B] text-[#E8EEF5] border border-[#2C3E52] rounded-sm cursor-pointer"
              >
                {copied ? <Check className="w-3 h-3 text-[#14B8A6]" /> : <Copy className="w-3 h-3" />}
                {copied ? 'Copied' : 'Copy JSON'}
              </button>
            </div>
            <pre className="bg-[#0B1016] border border-[#182330] rounded-sm p-3 font-mono-tabular text-[11px] text-[#CBD5E1] overflow-x-auto leading-relaxed">
              {rawJson}
            </pre>
          </div>
        </div>

        <div className="px-4 py-2.5 border-t border-[#1F2D3D] bg-[#0E151F] flex items-center justify-between gap-2">
          <span className="text-[11px] text-[#6C7F94]">
            Exports exclude credentials and preserve raw engine fields for NorthStar review.
          </span>
          <div className="flex items-center gap-2">
            <button
              type="button"
              onClick={onExportWindow}
              className="inline-flex items-center gap-1.5 px-3 py-1.5 text-xs font-semibold bg-[#1D2B3B] hover:bg-[#27394F] text-[#E8EEF5] border border-[#334861] rounded-sm cursor-pointer"
            >
              <Download className="w-3.5 h-3.5" aria-hidden="true" />
              Export versioned JSON
            </button>
            <button
              type="button"
              onClick={onClose}
              className="px-3 py-1.5 text-xs font-medium bg-[#0B1016] hover:bg-[#16202C] text-[#98A9BC] hover:text-[#E8EEF5] border border-[#1F2D3D] rounded-sm cursor-pointer"
            >
              Close
            </button>
          </div>
        </div>
      </div>
    </dialog>
  );
}
