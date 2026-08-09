// ---------------------------------------------------------------------------
// Presentation helpers. Backend stores UTC; the dashboard renders in the
// configured business timezone Africa/Kigali (spec §46/§75).
// ---------------------------------------------------------------------------

export const BUSINESS_TZ = 'Africa/Kigali';

const _fmt = (opts: Intl.DateTimeFormatOptions) =>
  new Intl.DateTimeFormat('en-GB', {timeZone: BUSINESS_TZ, ...opts});

export function formatDateTime(iso: string | null | undefined): string {
  if (!iso) return '—';
  const d = new Date(iso);
  if (Number.isNaN(d.getTime())) return '—';
  return _fmt({
    day: '2-digit', month: 'short', year: 'numeric',
    hour: '2-digit', minute: '2-digit',
  }).format(d);
}

export function formatDate(iso: string | null | undefined): string {
  if (!iso) return '—';
  const d = new Date(iso);
  if (Number.isNaN(d.getTime())) return '—';
  return _fmt({day: '2-digit', month: 'short', year: 'numeric'}).format(d);
}

export function formatTime(iso: string | null | undefined): string {
  if (!iso) return '—';
  const d = new Date(iso);
  if (Number.isNaN(d.getTime())) return '—';
  return _fmt({hour: '2-digit', minute: '2-digit'}).format(d);
}

/** Relative time ("just now", "5m ago") — timezone-independent. */
export function formatRelative(iso: string | null | undefined): string {
  if (!iso) return '—';
  const d = new Date(iso);
  if (Number.isNaN(d.getTime())) return '—';
  const secs = Math.max(0, Math.round((Date.now() - d.getTime()) / 1000));
  if (secs < 60) return 'just now';
  const mins = Math.round(secs / 60);
  if (mins < 60) return `${mins}m ago`;
  const hrs = Math.round(mins / 60);
  if (hrs < 24) return `${hrs}h ago`;
  const days = Math.round(hrs / 24);
  if (days < 30) return `${days}d ago`;
  return formatDate(iso);
}

// ---- Currency (spec §47/§76): every value carries its own currency -----------
export function formatCurrency(amount: number | null | undefined, currency?: string | null): string {
  if (amount === null || amount === undefined || Number.isNaN(amount)) return '—';
  try {
    return new Intl.NumberFormat('en-US', {
      style: 'currency',
      currency: currency || 'RWF',
      maximumFractionDigits: 0,
    }).format(amount);
  } catch {
    return `${Number(amount).toLocaleString()} ${currency || 'RWF'}`;
  }
}

export function formatNumber(n: number | null | undefined): string {
  if (n === null || n === undefined || Number.isNaN(n)) return '—';
  return Number(n).toLocaleString();
}

// ---- Deadline intelligence (spec §20) -----------------------------------------
export type DeadlineKind = 'CRITICAL' | 'URGENT' | 'ACTIVE' | 'PLANNING' | 'EXPIRED' | 'UNKNOWN';

export function deadlineInfo(iso: string | null | undefined): {kind: DeadlineKind; label: string} {
  if (!iso) return {kind: 'UNKNOWN', label: 'No deadline'};
  const d = new Date(iso);
  if (Number.isNaN(d.getTime())) return {kind: 'UNKNOWN', label: 'No deadline'};
  const days = Math.ceil((d.getTime() - Date.now()) / 86_400_000);
  if (days < 0) return {kind: 'EXPIRED', label: `Expired ${Math.abs(days)}d ago`};
  if (days === 0) return {kind: 'CRITICAL', label: 'Closes today'};
  if (days === 1) return {kind: 'CRITICAL', label: 'Closes in 1 day'};
  if (days <= 3) return {kind: 'CRITICAL', label: `Closes in ${days} days`};
  if (days <= 7) return {kind: 'URGENT', label: `Closes in ${days} days`};
  if (days <= 30) return {kind: 'ACTIVE', label: `Closes in ${days} days`};
  return {kind: 'PLANNING', label: `Closes in ${days} days`};
}

/** True when the deadline is inside a N-hour window (drives "needs attention"). */
export function isUrgentWithin(iso: string | null | undefined, hours: number): boolean {
  if (!iso) return false;
  const d = new Date(iso);
  if (Number.isNaN(d.getTime())) return false;
  const ms = d.getTime() - Date.now();
  return ms > 0 && ms <= hours * 3_600_000;
}

// ---- Misc --------------------------------------------------------------------
export function clampPct(n: number | null | undefined): number {
  if (n === null || n === undefined || Number.isNaN(n)) return 0;
  return Math.max(0, Math.min(100, Math.round(n * 100)));
}

export function pct(n: number | null | undefined): string {
  return `${clampPct(n)}%`;
}
