export const UNAVAILABLE = 'Unavailable';

export function isValidNumber(value: unknown): value is number {
  return typeof value === 'number' && Number.isFinite(value);
}

/**
 * Formats USD prices (e.g. 94300 -> "$94,300.00").
 * Preserves 0 distinctly; returns "Unavailable" for null/undefined/NaN.
 */
export function formatUsd(value: number | null | undefined, decimals = 2): string {
  if (!isValidNumber(value)) return UNAVAILABLE;
  const abs = Math.abs(value);
  const formatted = abs.toLocaleString('en-US', {
    minimumFractionDigits: decimals,
    maximumFractionDigits: decimals,
  });
  if (value < 0) return `-$${formatted}`;
  return `$${formatted}`;
}

/**
 * Formats signed USD price delta (e.g. +52.18 -> "+$52.18", -12.4 -> "-$12.40", 0 -> "$0.00").
 */
export function formatSignedUsdDelta(value: number | null | undefined, decimals = 2): string {
  if (!isValidNumber(value)) return UNAVAILABLE;
  if (Object.is(value, -0) || value === 0) {
    return `$${(0).toFixed(decimals)}`;
  }
  const abs = Math.abs(value).toLocaleString('en-US', {
    minimumFractionDigits: decimals,
    maximumFractionDigits: decimals,
  });
  return value > 0 ? `+$${abs}` : `-$${abs}`;
}

/**
 * Formats signed USD P&L using genuine minus sign for negative numbers (e.g. "−$138.17").
 */
export function formatSignedPnlUsd(value: number | null | undefined): string {
  if (!isValidNumber(value)) return UNAVAILABLE;
  if (Object.is(value, -0) || value === 0) return '$0.00';
  const abs = Math.abs(value).toLocaleString('en-US', {
    minimumFractionDigits: 2,
    maximumFractionDigits: 2,
  });
  return value > 0 ? `+$${abs}` : `−$${abs}`;
}

/**
 * Formats decimal quote (0..1) as cents: 0.59 -> "59¢", 0 -> "0¢", 0.585 -> "58.5¢".
 */
export function formatQuoteCents(value: number | null | undefined): string {
  if (!isValidNumber(value)) return UNAVAILABLE;
  const cents = Math.round(value * 1000) / 10;
  const text = Number.isInteger(cents) ? String(cents) : cents.toFixed(1);
  return `${text}¢`;
}

/**
 * Formats decimal probability (0..1) as percentage: 0.61 -> "61%", 0.58 -> "58%".
 */
export function formatProbabilityPct(value: number | null | undefined): string {
  if (!isValidNumber(value)) return UNAVAILABLE;
  const pct = Math.round(value * 1000) / 10;
  const text = Number.isInteger(pct) ? String(pct) : pct.toFixed(1);
  return `${text}%`;
}

/**
 * Formats decimal net edge as cents per contract:
 * 0 -> "0¢", 0.03 -> "+3¢", -0.06 -> "-6¢".
 */
export function formatEdgeCents(
  value: number | null | undefined,
  options?: { withUnit?: boolean; signedPositive?: boolean }
): string {
  if (!isValidNumber(value)) return UNAVAILABLE;
  const cents = Math.round(value * 1000) / 10;
  const unit = options?.withUnit ? ' / contract' : '';
  if (Object.is(cents, -0) || cents === 0) {
    return `0¢${unit}`;
  }
  const absText = Number.isInteger(Math.abs(cents))
    ? String(Math.abs(cents))
    : Math.abs(cents).toFixed(1);
  if (cents > 0) {
    const sign = options?.signedPositive ? '+' : '';
    return `${sign}${absText}¢${unit}`;
  }
  return `-${absText}¢${unit}`;
}

/**
 * Formats percentage point difference (e.g. +3 -> "+3 pp", -2.5 -> "-2.5 pp", 0 -> "0 pp").
 */
export function formatPercentagePoints(pp: number | null | undefined): string {
  if (!isValidNumber(pp)) return UNAVAILABLE;
  const rounded = Math.round(pp * 10) / 10;
  if (Object.is(rounded, -0) || rounded === 0) return '0 pp';
  const absText = Number.isInteger(Math.abs(rounded))
    ? String(Math.abs(rounded))
    : Math.abs(rounded).toFixed(1);
  return rounded > 0 ? `+${absText} pp` : `-${absText} pp`;
}

/**
 * Clamps remaining seconds at 0 and formats as MM:SS (e.g. 402 -> "06:42").
 */
export function formatCountdownMmSs(seconds: number | null | undefined): string {
  if (!isValidNumber(seconds)) return '--:--';
  const clamped = Math.max(0, Math.floor(seconds));
  const mins = Math.floor(clamped / 60);
  const secs = clamped % 60;
  return `${String(mins).padStart(2, '0')}:${String(secs).padStart(2, '0')}`;
}

export function formatUtcTime(isoOrMs: string | number | null | undefined, includeSeconds = true): string {
  if (isoOrMs === null || isoOrMs === undefined) return UNAVAILABLE;
  const ms = typeof isoOrMs === 'number' ? isoOrMs : Date.parse(isoOrMs);
  if (!Number.isFinite(ms)) return UNAVAILABLE;
  const d = new Date(ms);
  const hh = String(d.getUTCHours()).padStart(2, '0');
  const mm = String(d.getUTCMinutes()).padStart(2, '0');
  const ss = String(d.getUTCSeconds()).padStart(2, '0');
  return includeSeconds ? `${hh}:${mm}:${ss} UTC` : `${hh}:${mm} UTC`;
}

export function formatUtcDateAndTime(isoOrMs: string | number | null | undefined): string {
  if (isoOrMs === null || isoOrMs === undefined) return UNAVAILABLE;
  const ms = typeof isoOrMs === 'number' ? isoOrMs : Date.parse(isoOrMs);
  if (!Number.isFinite(ms)) return UNAVAILABLE;
  const d = new Date(ms);
  const yyyy = d.getUTCFullYear();
  const mon = String(d.getUTCMonth() + 1).padStart(2, '0');
  const day = String(d.getUTCDate()).padStart(2, '0');
  return `${yyyy}-${mon}-${day} ${formatUtcTime(ms, true)}`;
}

export function formatUtcInterval(openIso: string | null | undefined, closeIso: string | null | undefined): string {
  if (!openIso || !closeIso) return UNAVAILABLE;
  const openMs = Date.parse(openIso);
  const closeMs = Date.parse(closeIso);
  if (!Number.isFinite(openMs) || !Number.isFinite(closeMs)) return UNAVAILABLE;
  const o = new Date(openMs);
  const c = new Date(closeMs);
  const fmt = (d: Date) =>
    `${String(d.getUTCHours()).padStart(2, '0')}:${String(d.getUTCMinutes()).padStart(2, '0')}`;
  return `${fmt(o)}–${fmt(c)} UTC`;
}

export function formatAgeSeconds(ageSeconds: number | null | undefined): string {
  if (!isValidNumber(ageSeconds)) return UNAVAILABLE;
  const rounded = Math.max(0, Math.round(ageSeconds));
  if (rounded < 60) return `${rounded}s`;
  const mins = Math.floor(rounded / 60);
  const secs = rounded % 60;
  return `${mins}m ${secs}s`;
}
