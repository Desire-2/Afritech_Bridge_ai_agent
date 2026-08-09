// ---------------------------------------------------------------------------
// Sidebar navigation (spec §6/§60): icon rail with live badges computed from
// real API data, collapsible to an icon-only mode, plus the agent status
// footer. All numbers come from backend queries — never fabricated.
// ---------------------------------------------------------------------------

import {Link, useLocation} from 'react-router-dom';
import {useQuery} from '@tanstack/react-query';
import {useState} from 'react';
import {getOverview, listOpportunities} from '../api';
import {GROUP_LABELS, MOBILE_NAV, NAV_ITEMS} from '../utils/config';
import {deadlineInfo} from '../utils/format';
import {useActivityFeed, useSystemStatus} from '../realtime';
import {Overview} from '../types';

const COLLAPSE_KEY = 'sidebar_collapsed';

export function useSidebarBadges() {
  const overview = useQuery<Overview>({
    queryKey: ['overview'],
    queryFn: ({signal}) => getOverview({signal}),
    refetchInterval: 60000,
    staleTime: 15000,
  });
  const opps = useQuery<{opportunities: Array<{deadline: string | null}>}>({
    queryKey: ['opportunities'],
    queryFn: ({signal}) => listOpportunities({signal}),
    refetchInterval: 120000,
    staleTime: 30000,
  });
  const activity = useActivityFeed();

  const t = overview.data?.totals;
  const urgent = (opps.data?.opportunities ?? []).filter(
    (o) => deadlineInfo(o.deadline).kind === 'CRITICAL' || deadlineInfo(o.deadline).kind === 'URGENT',
  ).length;
  const running = (activity.data?.runs ?? []).some((r) => r.status === 'RUNNING');

  return {
    qualified: t?.qualified ?? 0,
    positiveReplies: t?.positive_replies ?? 0,
    urgent,
    running,
  };
}

export default function Sidebar() {
  const location = useLocation();
  const {health} = useSystemStatus();
  const badges = useSidebarBadges();
  const [collapsed, setCollapsed] = useState<boolean>(() => {
    try {
      return localStorage.getItem(COLLAPSE_KEY) === '1';
    } catch {
      return false;
    }
  });

  const toggleCollapse = () => {
    const next = !collapsed;
    setCollapsed(next);
    try {
      localStorage.setItem(COLLAPSE_KEY, next ? '1' : '0');
    } catch {
      /* non-fatal */
    }
  };

  const groups = [...new Set(NAV_ITEMS.map((n) => n.group))];
  const activeRun = badges.running ? 'Agent working' : 'Agent idle';

  const isActive = (item: {path: string}) =>
    location.pathname === item.path || location.pathname.startsWith(item.path + '/');

  const badgeFor = (key: string): number | null => {
    if (key === 'leads' && badges.qualified > 0) return badges.qualified;
    if (key === 'conversations' && badges.positiveReplies > 0) return badges.positiveReplies;
    if (key === 'opportunities' && badges.urgent > 0) return badges.urgent;
    return null;
  };

  const dot = !health.data ? 'dot off' : health.data.ai_configured && health.data.search_configured ? 'dot' : 'dot warn';

  return (
    <nav className={'sidebar' + (collapsed ? ' collapsed' : '')} aria-label="Main navigation">
      <div className="sidebar-scroll">
        {groups.map((g) => (
          <div className="nav-group" key={g}>
            {!collapsed && <div className="nav-group-label">{GROUP_LABELS[g]}</div>}
            {NAV_ITEMS.filter((n) => n.group === g).map((item) => {
              const active = isActive(item);
              const badge = badgeFor(item.key);
              return (
                <Link
                  key={item.key}
                  to={item.path}
                  className={active ? 'nav-item active' : 'nav-item'}
                  aria-current={active ? 'page' : undefined}
                  aria-label={collapsed ? item.label : undefined}
                  title={collapsed ? item.label : undefined}
                  data-badge={badge != null ? String(badge) : undefined}
                >
                  <span className="nav-icon" aria-hidden="true">{item.icon}</span>
                  {!collapsed && <span className="nav-label">{item.label}</span>}
                  {badge != null && <span className="nav-badge" aria-label={`${badge} ${item.label}`}>{badge > 99 ? '99+' : badge}</span>}
                  {item.key === 'agent' && badges.running && (
                    <span className="nav-live" title={activeRun} aria-label="Agent working"><span className="dot" /></span>
                  )}
                </Link>
              );
            })}
          </div>
        ))}
      </div>

      <div className="sidebar-foot">
        {!collapsed && (
          <div className="agent-card" title="Agent + service health">
            <span className={dot} aria-hidden="true" />
            <div className="agent-card-txt">
              <strong>{badges.running ? 'Working' : 'Idle'}</strong>
              <small>{health.data ? `${health.data.search_provider} · ${health.data.email_mode}` : 'connecting…'}</small>
            </div>
          </div>
        )}
        <button
          className="sidebar-collapse"
          onClick={toggleCollapse}
          aria-label={collapsed ? 'Expand sidebar' : 'Collapse sidebar'}
          title={collapsed ? 'Expand sidebar' : 'Collapse sidebar'}
        >
          {collapsed ? '»' : '«'}
        </button>
      </div>
    </nav>
  );
}

/** Mobile bottom navigation (spec §60) — the five key destinations, fixed bar. */
export function MobileNav() {
  const location = useLocation();
  const badges = useSidebarBadges();

  const badgeFor = (key: string): number | null => {
    if (key === 'leads' && badges.qualified > 0) return badges.qualified;
    if (key === 'opportunities' && badges.urgent > 0) return badges.urgent;
    return null;
  };

  return (
    <nav className="mobile-nav" aria-label="Quick navigation">
      {MOBILE_NAV.map((item) => {
        const active = location.pathname === item.path || location.pathname.startsWith(item.path + '/');
        const badge = badgeFor(item.key);
        return (
          <Link key={item.key} to={item.path} className={active ? 'mobile-nav-item active' : 'mobile-nav-item'} aria-current={active ? 'page' : undefined}>
            <span className="mobile-nav-icon" aria-hidden="true">
              {item.icon}
              {badge != null && <span className="mobile-nav-badge">{badge > 99 ? '99+' : badge}</span>}
            </span>
            <small>{item.label.split(' ')[0]}</small>
          </Link>
        );
      })}
    </nav>
  );
}
