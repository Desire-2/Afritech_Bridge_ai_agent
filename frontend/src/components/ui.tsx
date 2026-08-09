// ---------------------------------------------------------------------------
// Design-system primitives (spec §57/§71/§72). No duplicated markup.
// ---------------------------------------------------------------------------

import {ReactNode} from 'react';
import {pct} from '../utils/format';

export type Tone = '' | 'g' | 'o' | 'r' | 'b';

export function Chip({children, tone = '', className = ''}: {children: ReactNode; tone?: Tone; className?: string}) {
  return <span className={`chip ${tone ? `chip ${tone}` : ''} ${className}`.trim()}>{children}</span>;
}

export function Badge({children, tone = ''}: {children: ReactNode; tone?: Tone}) {
  return <span className={`badge ${tone}`.trim()}>{children}</span>;
}

export function SectionTitle({children}: {children: ReactNode}) {
  return <div className="section-title">{children}</div>;
}

export function Card({children, className = '', style}: {children: ReactNode; className?: string; style?: React.CSSProperties}) {
  return (
    <div className={`card ${className}`.trim()} style={style}>
      {children}
    </div>
  );
}

export function MetricCard({label, value, sub, tone = ''}: {label: string; value: ReactNode; sub?: ReactNode; tone?: '' | 'green' | 'gold'}) {
  return (
    <div className="card">
      <div className={`big ${tone}`.trim()}>{value}</div>
      <div className="label">{label}</div>
      {sub && <div className="small muted" style={{marginTop: 4}}>{sub}</div>}
    </div>
  );
}

export function StatusDot({state}: {state: 'operational' | 'degraded' | 'offline' | 'unknown'}) {
  const cls = state === 'operational' ? 'dot' : state === 'degraded' ? 'dot warn' : 'dot off';
  const label = state === 'operational' ? 'Operational' : state === 'degraded' ? 'Degraded' : state === 'offline' ? 'Offline' : 'Unknown';
  return (
    <span className="status-dot-wrap" role="img" aria-label={label}>
      <span className={cls} aria-hidden="true" />
      <span className="status-dot-label">{label}</span>
    </span>
  );
}

export function ScoreBadge({score}: {score: number | null | undefined}) {
  const s = typeof score === 'number' ? score : 0;
  const cls = s >= 75 ? 'score-hi' : s >= 60 ? 'score-mid' : 'score-lo';
  return (
    <span className={`score-badge ${cls}`} title={`Opportunity score ${s}/100`}>
      {s}
      <span className="score-max">/100</span>
    </span>
  );
}

/** Confidence badge: accepts 0..1 (fraction) or 0..100 (int). */
export function ConfidenceBadge({value}: {value: number | null | undefined}) {
  if (value === null || value === undefined || Number.isNaN(value)) {
    return <span className="small muted">—</span>;
  }
  const v = value <= 1 ? value * 100 : value;
  const cls = v >= 75 ? 'conf-hi' : v >= 50 ? 'conf-mid' : 'conf-lo';
  return (
    <span className={`conf-badge ${cls}`} title={`Confidence ${Math.round(v)}%`}>
      {pct(v)}
    </span>
  );
}

export function EmptyState({title, hint, action}: {title: string; hint?: string; action?: ReactNode}) {
  return (
    <div className="empty">
      <div style={{fontWeight: 600, color: 'var(--txt)'}}>{title}</div>
      {hint && <div style={{marginTop: 6}}>{hint}</div>}
      {action && <div style={{marginTop: 14}}>{action}</div>}
    </div>
  );
}

export function ErrorState({message, onRetry, compact}: {message: string; onRetry?: () => void; compact?: boolean}) {
  return (
    <div className="empty error" role="alert">
      <div style={{fontWeight: 600}}>Unable to load data.</div>
      <div style={{marginTop: 6}}>{message}</div>
      <div className="row-flex" style={{justifyContent: 'center', marginTop: 14}}>
        {onRetry && (
          <button className="btn-ghost" onClick={onRetry}>Retry</button>
        )}
      </div>
      {!compact && (
        <div className="small muted" style={{marginTop: 8}}>
          The server may be unavailable or your session may have expired.
        </div>
      )}
    </div>
  );
}

export function Skeleton({lines = 3}: {lines?: number}) {
  return (
    <div aria-busy="true" aria-label="Loading">
      {Array.from({length: lines}).map((_, i) => (
        <div key={i} className="skeleton" style={{height: 14, marginBottom: 10, width: `${100 - i * 18}%`}} />
      ))}
    </div>
  );
}

export function LoadingBlock({label = 'Loading…'}: {label?: string}) {
  return (
    <div className="empty">
      <span className="spin" aria-hidden="true" /> <span style={{marginLeft: 8}}>{label}</span>
    </div>
  );
}

export function FactBadge({claimType}: {claimType?: string | null}) {
  const t = (claimType || '').toUpperCase();
  if (!t) return null;
  const cls = t === 'FACT' ? 'fact' : t === 'INFERENCE' ? 'inference' : t === 'HYPOTHESIS' ? 'hypothesis' : 'fact';
  return <span className={`claim-badge ${cls}`}>{t}</span>;
}
