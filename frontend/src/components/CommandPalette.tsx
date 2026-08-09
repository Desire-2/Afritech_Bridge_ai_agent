// ---------------------------------------------------------------------------
// Global command palette (spec §13/§14): ⌘K / Ctrl+K. Real server-side search
// over organizations, leads, people, opportunities and jobs; real commands
// that enqueue agent jobs or navigate. No mock results.
// ---------------------------------------------------------------------------

import {useEffect, useMemo, useRef, useState} from 'react';
import {useNavigate} from 'react-router-dom';
import {useQuery} from '@tanstack/react-query';
import {listContacts, listJobOpportunities, listLeads, listOpportunities, listOrganizations, trigger} from '../api';
import {serviceLabel} from '../utils/config';

function useDebounce<T>(value: T, ms: number): T {
  const [v, setV] = useState(value);
  useEffect(() => {
    const t = setTimeout(() => setV(value), ms);
    return () => clearTimeout(t);
  }, [value, ms]);
  return v;
}

interface PaletteItem {
  id: string;
  group: string;
  label: string;
  sub?: string;
  to?: string;
  action?: () => void;
}

export function CommandPalette() {
  const [open, setOpen] = useState(false);
  const [q, setQ] = useState('');
  const [idx, setIdx] = useState(0);
  const navigate = useNavigate();
  const inputRef = useRef<HTMLInputElement>(null);
  const debounced = useDebounce(q, 250);

  useEffect(() => {
    const onKey = (e: KeyboardEvent) => {
      if ((e.metaKey || e.ctrlKey) && e.key.toLowerCase() === 'k') {
        e.preventDefault();
        setOpen((o) => {
          if (!o) setQ('');
          return !o;
        });
      }
      if (e.key === 'Escape') setOpen(false);
    };
    document.addEventListener('keydown', onKey);
    return () => document.removeEventListener('keydown', onKey);
  }, []);

  useEffect(() => {
    if (open) setTimeout(() => inputRef.current?.focus(), 10);
  }, [open]);

  const searchable = open && debounced.trim().length >= 2;

  const orgs = useQuery({
    queryKey: ['palette-orgs', debounced],
    queryFn: ({signal}) => listOrganizations({q: debounced, pageSize: 5}, {signal}),
    enabled: searchable,
  });
  const leads = useQuery({
    queryKey: ['palette-leads', debounced],
    queryFn: ({signal}) => listLeads({q: debounced, pageSize: 5}, {signal}),
    enabled: searchable,
  });
  const contacts = useQuery({
    queryKey: ['palette-contacts', debounced],
    queryFn: ({signal}) => listContacts({q: debounced, pageSize: 5}, {signal}),
    enabled: searchable,
  });
  const opps = useQuery({
    queryKey: ['palette-opps', debounced],
    queryFn: ({signal}) => listOpportunities({signal}),
    enabled: open,
  });
  const jobs = useQuery({
    queryKey: ['palette-jobs'],
    queryFn: ({signal}) => listJobOpportunities({signal}),
    enabled: open,
  });

  const runCommand = (kind: 'daily' | 'discovery' | 'retry_failed' | 'retry_due') => () => {
    void trigger(kind);
    setOpen(false);
    navigate('/agent');
  };

  const items = useMemo<PaletteItem[]>(() => {
    const list: PaletteItem[] = [];
    for (const o of orgs.data?.items ?? []) {
      list.push({id: `org-${o.id}`, group: 'Organizations', label: o.name, sub: o.country || o.domain || undefined, to: `/organizations/${o.id}`});
    }
    for (const l of leads.data?.items ?? []) {
      list.push({id: `lead-${l.id}`, group: 'Leads', label: l.title, sub: `${l.lead_score}/100 · ${serviceLabel(l.service_offer)}`, to: `/leads/${l.id}`});
    }
    for (const c of contacts.data?.items ?? []) {
      list.push({id: `contact-${c.id}`, group: 'People', label: c.full_name || c.email || 'Contact', sub: `${c.role || ''} · ${c.organization.name}`.trim(), to: `/contacts`});
    }
    const ql = (debounced || '').toLowerCase();
    for (const o of opps.data?.opportunities ?? []) {
      if (ql && !o.title.toLowerCase().includes(ql)) continue;
      list.push({id: `opp-${o.id}`, group: 'Opportunities', label: o.title, sub: `${o.type}${o.country ? ' · ' + o.country : ''}`, to: '/opportunities'});
    }
    for (const j of jobs.data ?? []) {
      if (ql && !j.title.toLowerCase().includes(ql)) continue;
      list.push({id: `job-${j.id}`, group: 'Jobs', label: j.title, sub: `${j.company || ''}${j.country ? ' · ' + j.country : ''}`, to: '/jobs'});
    }
    // Commands — only when the search box is empty (they're actions, not results)
    if (!ql) {
      list.push(
        {id: 'cmd-urgent', group: 'Commands', label: 'View urgent opportunities', to: '/opportunities'},
        {id: 'cmd-activity', group: 'Commands', label: 'View agent activity', to: '/agent'},
        {id: 'cmd-attention', group: 'Commands', label: 'View items needing attention', to: '/attention'},
        {id: 'cmd-report', group: 'Commands', label: 'Generate / view daily report', to: '/reports'},
        {id: 'cmd-daily', group: 'Commands', label: 'Run daily cycle (enqueue job)', action: runCommand('daily')},
        {id: 'cmd-discovery', group: 'Commands', label: 'Run discovery now (enqueue job)', action: runCommand('discovery')},
        {id: 'cmd-retry', group: 'Commands', label: 'Retry failed agent steps', action: runCommand('retry_failed')},
        {id: 'cmd-retrydue', group: 'Commands', label: 'Retry rate-limited steps', action: runCommand('retry_due')},
      );
    }
    return list;
  }, [orgs.data, leads.data, contacts.data, opps.data, jobs.data, debounced]); // eslint-disable-line react-hooks/exhaustive-deps

  const groups = useMemo(() => {
    const g = new Map<string, PaletteItem[]>();
    for (const it of items) {
      if (!g.has(it.group)) g.set(it.group, []);
      g.get(it.group)!.push(it);
    }
    return [...g.entries()];
  }, [items]);

  useEffect(() => setIdx(0), [q]);

  const pick = (it: PaletteItem) => {
    setOpen(false);
    if (it.action) it.action();
    else if (it.to) navigate(it.to);
  };

  if (!open) return null;

  return (
    <div className="palette-backdrop" onClick={(e) => e.target === e.currentTarget && setOpen(false)}>
      <div className="palette" role="dialog" aria-modal="true" aria-label="Command palette">
        <input
          ref={inputRef}
          value={q}
          onChange={(e) => setQ(e.target.value)}
          onKeyDown={(e) => {
            if (e.key === 'ArrowDown') { e.preventDefault(); setIdx((i) => Math.min(items.length - 1, i + 1)); }
            if (e.key === 'ArrowUp') { e.preventDefault(); setIdx((i) => Math.max(0, i - 1)); }
            if (e.key === 'Enter' && items[idx]) pick(items[idx]);
          }}
          placeholder="Search organizations, leads, people, opportunities… (Ctrl+K to close)"
          aria-label="Global search"
        />
        <div className="palette-results">
          {q.trim().length >= 2 && items.length === 0 && (
            <div className="empty">No matches for “{q}”</div>
          )}
          {q.trim().length < 2 && items.length === 0 && (
            <div className="empty small">Type at least 2 characters to search, or pick a command</div>
          )}
          {groups.map(([group, list]) => (
            <div key={group} className="palette-group">
              <div className="palette-group-label">{group}</div>
              {list.map((it) => {
                const i = items.indexOf(it);
                return (
                  <button key={it.id} className={i === idx ? 'palette-item active' : 'palette-item'} onMouseEnter={() => setIdx(i)} onClick={() => pick(it)}>
                    <span style={{fontWeight: 600}}>{it.label}</span>
                    {it.sub && <span className="small muted">{it.sub}</span>}
                  </button>
                );
              })}
            </div>
          ))}
        </div>
      </div>
    </div>
  );
}
