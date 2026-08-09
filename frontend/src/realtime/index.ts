// ---------------------------------------------------------------------------
// Realtime layer (spec §9/§10/§68/§107).
//
// The backend exposes no WebSocket/SSE channel today, so — per the spec's
// own fallback — we poll lightweight endpoints (health 30s, activity 15s,
// opportunities 120s) and publish *real* events onto a client-side event bus.
// No event is ever simulated: everything comes from the API.
// ---------------------------------------------------------------------------

import {useEffect, useRef, useState} from 'react';
import {useQuery} from '@tanstack/react-query';
import {getActivity, getHealth, listOpportunities} from '../api';
import {ActivityRun, Health, OpportunityItem} from '../types';
import {deadlineInfo} from '../utils/format';
import {isPositiveReply} from '../utils/config';

// ---- Typed event bus ---------------------------------------------------------
export interface AgentEvent {
  type: string;
  payload: unknown;
  at: string;
}

const listeners = new Map<string, Set<(e: AgentEvent) => void>>();

export function emit(type: string, payload: unknown): void {
  const ev: AgentEvent = {type, payload, at: new Date().toISOString()};
  for (const fn of listeners.get(type) ?? []) {
    try {
      fn(ev);
    } catch {
      /* a bad listener must not break the bus */
    }
  }
}

export function subscribe(type: string, fn: (e: AgentEvent) => void): () => void {
  if (!listeners.has(type)) listeners.set(type, new Set());
  listeners.get(type)!.add(fn);
  return () => {
    listeners.get(type)?.delete(fn);
  };
}

export function useAgentEvent(type: string, fn: (e: AgentEvent) => void): void {
  useEffect(() => subscribe(type, fn), [type, fn]);
}

// ---- System status (spec §7) ---------------------------------------------------
export interface SystemStatusRow {
  key: string;
  label: string;
  state: 'operational' | 'degraded' | 'offline' | 'unknown' | 'na';
  detail: string;
}

export function useSystemStatus() {
  const health = useQuery<Health>({
    queryKey: ['health'],
    queryFn: ({signal}) => getHealth({signal}),
    refetchInterval: 30000,
    retry: 2,
  });

  const rows: SystemStatusRow[] = (() => {
    const h = health.data;
    if (health.isError) {
      return [
        {key: 'api', label: 'API', state: 'offline', detail: 'Cannot reach the API'},
        {key: 'db', label: 'Database', state: 'unknown', detail: 'Unreachable via API'},
        {key: 'search', label: 'AgentSearch', state: 'unknown', detail: 'Unavailable'},
        {key: 'ai', label: 'AI provider', state: 'unknown', detail: 'Unavailable'},
        {key: 'email', label: 'Email', state: 'unknown', detail: 'Unavailable'},
        {key: 'worker', label: 'Worker', state: 'unknown', detail: 'Unavailable'},
        {key: 'scheduler', label: 'Scheduler', state: 'unknown', detail: 'Unavailable'},
      ];
    }
    if (!h) {
      return [
        {key: 'api', label: 'API', state: 'unknown', detail: 'Connecting…'},
        {key: 'search', label: 'AgentSearch', state: 'unknown', detail: '…'},
        {key: 'ai', label: 'AI provider', state: 'unknown', detail: '…'},
        {key: 'email', label: 'Email', state: 'unknown', detail: '…'},
        {key: 'worker', label: 'Worker', state: 'unknown', detail: '…'},
        {key: 'scheduler', label: 'Scheduler', state: 'unknown', detail: '…'},
      ];
    }
    return [
      {key: 'api', label: 'API', state: 'operational', detail: h.service},
      {key: 'db', label: 'Database', state: 'operational', detail: 'Healthy (via API)'},
      {
        key: 'search', label: 'AgentSearch', state: h.agent_search_reachable ? 'operational' : 'degraded',
        detail: h.search_provider === 'agent_search'
          ? (h.agent_search_reachable ? 'Reachable' : 'Unreachable — fallbacks enabled')
          : `${h.search_provider}${h.search_configured ? ' (configured)' : ' (seed sources)'}`,
      },
      {
        key: 'ai', label: 'AI provider', state: h.ai_configured ? 'operational' : 'degraded',
        detail: h.ai_configured ? `${h.ai_provider} · ${h.ai_strong_model ?? ''}` : `${h.ai_provider} — offline heuristics`,
      },
      {
        key: 'email', label: 'Email', state: h.can_send_email ? 'operational' : 'degraded',
        detail: h.can_send_email ? `${h.email_mode} — sending enabled` : `${h.email_mode} — log / dry-run only`,
      },
    ];
  })();

  return {health, rows};
}

// ---- Agent activity (spec §8/§114) ---------------------------------------------
export function useActivityFeed() {
  return useQuery({
    queryKey: ['activity'],
    queryFn: ({signal}) => getActivity(20, {signal}),
    refetchInterval: 15000,
    staleTime: 5000,
  });
}

/** The single most recent / currently running agent run (for the always-visible
 * activity indicator). Progress is derived from real fields only — no fake %. */
export function useLatestAgentRun(): {
  running: ActivityRun | undefined;
  latest: ActivityRun | undefined;
  loaded: boolean;
} {
  const feed = useActivityFeed();
  const runs = feed.data?.runs ?? [];
  return {
    running: runs.find((r) => r.status === 'RUNNING'),
    latest: runs[0],
    loaded: feed.data !== undefined,
  };
}

/** Watcher mounted in the app shell: converts polled API state into events on
 * the bus (run started/completed/failed, reply received) by diffing. */
export function ActivityWatcher() {
  const feed = useActivityFeed();
  const seenRuns = useRef<Set<number>>(new Set());
  const seenResponses = useRef<Set<number>>(new Set());
  const prevStatus = useRef<Map<number, string>>(new Map());

  useEffect(() => {
    for (const r of feed.data?.runs ?? []) {
      const prev = prevStatus.current.get(r.id);
      if (!seenRuns.current.has(r.id)) {
        emit('agent.run.started', {run: r});
        seenRuns.current.add(r.id);
      } else if (prev && prev === 'RUNNING' && r.status !== 'RUNNING') {
        emit(r.status === 'FAILED' ? 'agent.run.failed' : 'agent.run.completed', {run: r});
      }
      prevStatus.current.set(r.id, r.status);
    }
    for (const resp of feed.data?.responses ?? []) {
      if (seenResponses.current.has(resp.id)) continue;
      seenResponses.current.add(resp.id);
      emit(
        isPositiveReply(resp.classification) ? 'conversation.positive' : 'conversation.received',
        {response: resp},
      );
    }
  }, [feed.data]);

  return null;
}

// ---- Notifications (spec §68/§69) ------------------------------------------------
export interface UiNotification {
  id: string;
  kind: 'danger' | 'warning' | 'success' | 'info';
  title: string;
  detail?: string;
  link?: string;
  at: string;
  read: boolean;
}

const READ_KEY = 'notif_read';

export function useNotifications() {
  const feed = useActivityFeed();
  const opps = useQuery<{opportunities: OpportunityItem[]}>({
    queryKey: ['opportunities'],
    queryFn: ({signal}) => listOpportunities({signal}),
    refetchInterval: 120000,
  });

  const [readIds, setReadIds] = useState<Set<string>>(
    () => new Set(JSON.parse(localStorage.getItem(READ_KEY) || '[]') as string[]),
  );
  // Latest notification ids tracked in a ref so the persistence effect only
  // runs when readIds changes (not on every poll render — spec §10).
  const notifIdsRef = useRef<string[]>([]);

  const notifications = ((): UiNotification[] => {
    const list: UiNotification[] = [];
    for (const r of feed.data?.runs ?? []) {
      const id = `run-${r.id}`;
      if (r.status === 'FAILED') {
        list.push({id, kind: 'danger', title: `Agent run failed — ${r.agent_name}`,
                   detail: (r.error || '').slice(0, 140), link: `/runs/${r.id}`,
                   at: r.finished_at || r.started_at, read: readIds.has(id)});
      } else if (r.status === 'RETRY_SCHEDULED') {
        list.push({id, kind: 'warning', title: 'Agent step rate-limited',
                   detail: `${r.agent_name} will retry automatically when the cooldown passes`,
                   link: `/runs/${r.id}`, at: r.started_at, read: readIds.has(id)});
      }
    }
    for (const resp of feed.data?.responses ?? []) {
      const id = `resp-${resp.id}`;
      const positive = isPositiveReply(resp.classification);
      list.push({
        id, kind: positive ? 'success' : 'info',
        title: positive ? 'Positive reply received' : 'New reply received',
        detail: resp.raw_text.slice(0, 120),
        link: resp.lead_id ? `/leads/${resp.lead_id}` : undefined,
        at: resp.created_at, read: readIds.has(id),
      });
    }
    for (const o of opps.data?.opportunities ?? []) {
      const info = deadlineInfo(o.deadline);
      if (info.kind === 'CRITICAL' || info.kind === 'URGENT') {
        const id = `opp-${o.id}`;
        list.push({id, kind: 'warning', title: `${o.type} deadline — ${info.label}`,
                   detail: o.title, link: '/opportunities',
                   at: o.deadline || '', read: readIds.has(id)});
      }
    }
    list.sort((a, b) => b.at.localeCompare(a.at));
    return list.slice(0, 30);
  })();

  notifIdsRef.current = notifications.map((n) => n.id);

  useEffect(() => {
    const current = new Set(notifIdsRef.current);
    const next = new Set([...readIds].filter((id) => current.has(id)));
    localStorage.setItem(READ_KEY, JSON.stringify([...next]));
  }, [readIds]);

  const markRead = (id: string) => {
    setReadIds((prev) => new Set(prev).add(id));
  };
  const markAllRead = () => {
    setReadIds((prev) => new Set([...prev, ...notifications.map((n) => n.id)]));
  };

  const unread = notifications.filter((n) => !n.read).length;
  return {notifications, unread, markRead, markAllRead};
}
