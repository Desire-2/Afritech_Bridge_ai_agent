// ---------------------------------------------------------------------------
// Controls: Tabs, FilterBar, SearchInput, Drawer (spec §27/§57/§67).
// ---------------------------------------------------------------------------

import {ReactNode, useEffect, useRef} from 'react';

export interface TabDef {
  key: string;
  label: string;
  count?: number;
}

export function Tabs({tabs, active, onChange}: {tabs: TabDef[]; active: string; onChange: (key: string) => void}) {
  return (
    <div className="tabs" role="tablist">
      {tabs.map((t) => (
        <button
          key={t.key}
          role="tab"
          aria-selected={t.key === active}
          className={t.key === active ? 'tab active' : 'tab'}
          onClick={() => onChange(t.key)}
        >
          {t.label}
          {typeof t.count === 'number' && <span className="tab-count">{t.count}</span>}
        </button>
      ))}
    </div>
  );
}

export interface FilterOption {
  value: string;
  label: string;
}

export interface FilterDef {
  key: string;
  label: string;
  options: FilterOption[];
  allLabel?: string;
}

export function FilterBar({filters, values, onChange}: {
  filters: FilterDef[];
  values: Record<string, string>;
  onChange: (key: string, value: string) => void;
}) {
  return (
    <div className="filter-bar" role="group" aria-label="Filters">
      {filters.map((f) => (
        <label key={f.key} className="filter-field">
          <span className="small muted">{f.label}</span>
          <select
            value={values[f.key] || ''}
            onChange={(e) => onChange(f.key, e.target.value)}
            aria-label={f.label}
          >
            <option value="">{f.allLabel || 'All'}</option>
            {f.options.map((o) => (
              <option key={o.value} value={o.value}>{o.label}</option>
            ))}
          </select>
        </label>
      ))}
    </div>
  );
}

export function SearchInput({value, onChange, placeholder, autoFocus}: {
  value: string;
  onChange: (v: string) => void;
  placeholder?: string;
  autoFocus?: boolean;
}) {
  return (
    <div className="search-field">
      <span aria-hidden="true" className="search-icon">⌕</span>
      <input
        type="search"
        value={value}
        onChange={(e) => onChange(e.target.value)}
        placeholder={placeholder}
        aria-label={placeholder}
        autoFocus={autoFocus}
      />
    </div>
  );
}

/** Accessible drawer: Esc to close, click-outside, aria-modal (spec §27/§56). */
export function Drawer({title, open, onClose, children, width = 480}: {
  title: string;
  open: boolean;
  onClose: () => void;
  children: ReactNode;
  width?: number;
}) {
  const ref = useRef<HTMLDivElement>(null);

  useEffect(() => {
    if (!open) return;
    const onKey = (e: KeyboardEvent) => {
      if (e.key === 'Escape') onClose();
    };
    document.addEventListener('keydown', onKey);
    const prevFocus = document.activeElement as HTMLElement | null;
    ref.current?.querySelector<HTMLElement>('button, input')?.focus();
    return () => {
      document.removeEventListener('keydown', onKey);
      prevFocus?.focus();
    };
  }, [open, onClose]);

  if (!open) return null;
  return (
    <div
      className="drawer-backdrop"
      onClick={(e) => {
        if (e.target === e.currentTarget) onClose();
      }}
    >
      <div
        ref={ref}
        className="drawer"
        style={{width: `min(${width}px, 94vw)`}}
        role="dialog"
        aria-modal="true"
        aria-label={title}
      >
        <div className="drawer-head">
          <h3 style={{margin: 0}}>{title}</h3>
          <button className="btn-ghost small-btn" onClick={onClose} aria-label="Close">✕ Close</button>
        </div>
        <div className="drawer-body">{children}</div>
      </div>
    </div>
  );
}
