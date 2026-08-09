// ---------------------------------------------------------------------------
// Intelligence panels (spec §21/§52/§28/§7/§8/§68/§86).
// ---------------------------------------------------------------------------

import {ReactNode} from 'react';
import {Link} from 'react-router-dom';
import {ScoreBreakdown as ScoreBreakdownType, Lead} from '../types';
import {pct, formatRelative} from '../utils/format';
import {serviceLabel} from '../utils/config';
import {ConfidenceBadge, ScoreBadge, SectionTitle, Badge} from './ui';
import {useNotifications, useLatestAgentRun, useSystemStatus, useActivityFeed} from '../realtime';

// ---- "Why this score?" (spec §21/§52/§85) ------------------------------------
export function ScoreBreakdown({breakdown}: {breakdown?: ScoreBreakdownType | null}) {
  if (!breakdown || Object.keys(breakdown).length === 0) return null;
  return (
    <div>
      <div className="section-title">Why this score?</div>
      <div className="score-breakdown">
        {Object.entries(breakdown).map(([dim, s]) => (
          <div className="mini-stat" key={dim} title={`weight ${Math.round(s.weight * 100)}%`}>
            <span className="small">{dim.replace(/_/g, ' ')}</span>
            <div className="bar">
              <span style={{width: `${Math.max(2, Math.round(s.score * 100))}%`}} />
            </div>
            <span className="small muted">{Math.round(s.score * 100)}%</span>
          </div>
        ))}
      </div>
    </div>
  );
}

// ---- "What should I do?" — derived from REAL lead state (spec §28/§86) -------
export function recommendedNextAction(lead: Lead): {action: string; reason: string; timing?: string} {
  const needsContact = !(lead.confidence_report as Record<string, unknown> | null)?.contact_confidence;
  const hasContacts = (lead.confidence_report as Record<string, unknown> | null)?.contact_confidence !== 0;
  const score = lead.lead_score;
  const stage = lead.stage;

  if (stage === 'MEETING') {
    return {action: `Prepare the meeting with ${lead.organization_id ? 'the organization' : 'the contact'}`, reason: 'The lead has reached MEETING stage — the next milestone is a proposal.', timing: 'Immediately'};
  }
  if (stage === 'PROPOSAL') {
    return {action: 'Send / follow up on the proposal', reason: 'The lead is in PROPOSAL stage — persistence converts.', timing: '3–7 days'};
  }
  if (score >= 75 && stage === 'QUALIFIED') {
    return {action: 'Queue outreach to the primary contact', reason: `Scored ${score}/100 with a strong evidence base — the backend qualifies this for outreach.`, timing: 'Within 24 hours'};
  }
  if (score >= 60 && stage === 'RESEARCHING') {
    return {action: 'Let the agent finish qualification before outreach', reason: `Scored ${score}/100 but still in RESEARCHING — outreach starts at QUALIFIED.`, timing: 'Next research cycle'};
  }
  if (score >= 60 && needsContact) {
    return {action: 'Verify the decision-maker contact before outreach', reason: 'No verified contact confidence — outreach must not guess email addresses.', timing: 'Before the next campaign'};
  }
  if (score >= 60) {
    return {action: 'Monitor for new signals', reason: `Scored ${score}/100 but no contact is verified yet — wait for a verified channel.`, timing: 'Ongoing'};
  }
  return {action: 'Keep researching', reason: `Scored ${score}/100 — below the outreach threshold. The agent continues to look for supporting evidence.`, timing: 'Next research cycle'};
}

export function RecommendationCard({lead}: {lead: Lead}) {
  const rec = recommendedNextAction(lead);
  return (
    <div className="rec-card">
      <div className="section-title">Recommended next action</div>
      <div style={{fontWeight: 700}}>{rec.action}</div>
      <div className="small muted" style={{marginTop: 6}}>{rec.reason}</div>
      {rec.timing && (
        <div className="row-flex" style={{marginTop: 10}}>
          <Badge tone="b">Suggested timing: {rec.timing}</Badge>
        </div>
      )}
    </div>
  );
}

// ---- Score header (spec §52) ---------------------------------------------------
export function LeadScoreHeader({lead}: {lead: Lead}) {
  return (
    <div className="row-flex" style={{gap: 12}}>
      <ScoreBadge score={lead.lead_score} />
      <div>
        <div className="small muted">Confidence</div>
        <ConfidenceBadge value={lead.confidence_score} />
      </div>
      <div>
        <div className="small muted">Service</div>
        <div className="small">{serviceLabel(lead.service_offer)}</div>
      </div>
      {lead.research_depth ? (
        <div>
          <div className="small muted">Research depth</div>
          <div className="small">Level {lead.research_depth} / 5</div>
        </div>
      ) : null}
    </div>
  );
}

// ---- Timeline (research / run, spec §21/§44) ------------------------------------
export interface TimelineItem {
  title: string;
  detail?: string;
  at?: string | null;
  tone?: 'ok' | 'err' | 'warn';
}

export function Timeline({items}: {items: TimelineItem[]}) {
  if (items.length === 0) return null;
  return (
    <div className="timeline">
      {items.map((ev, i) => (
        <div className="tl-item" key={i}>
          <span className={`tl-dot ${ev.tone || ''}`} />
          <div>
            <div className="tl-event">{ev.title}</div>
            {ev.detail && <div className="small muted">{ev.detail}</div>}
            {ev.at && (
              <div className="small" style={{color: 'var(--muted)', opacity: 0.7}}>
                {formatRelative(ev.at)} · <time>{new Date(ev.at).toLocaleString('en-GB', {timeZone: 'Africa/Kigali', day: '2-digit', month: 'short', hour: '2-digit', minute: '2-digit'})}</time>
              </div>
            )}
          </div>
        </div>
      ))}
    </div>
  );
}

// ---- Breadcrumbs (spec §93) ------------------------------------------------------
export function Breadcrumbs({items}: {items: {label: string; to?: string}[]}) {
  return (
    <nav className="crumbs" aria-label="Breadcrumb">
      {items.map((it, i) => (
        <span key={i}>
          {i > 0 && <span className="crumb-sep">/</span>}
          {it.to ? <Link className="link" to={it.to}>{it.label}</Link> : <span className="crumb-current">{it.label}</span>}
        </span>
      ))}
    </nav>
  );
}

// ---- Agent activity (spec §8) ------------------------------------------------------
export function AgentActivity() {
  const {running, latest, loaded} = useLatestAgentRun();
  const run = running || latest;
  if (!loaded) {
    return (
      <div className="agent-activity">
        <div className="row-flex"><span className="dot warn" /> <b>AI agent</b> <span className="small muted">connecting…</span></div>
      </div>
    );
  }
  if (!run) {
    return (
      <div className="agent-activity">
        <div className="row-flex"><span className="dot" /> <b>AI agent</b> <span className="small muted">idle — waiting for the next cycle</span></div>
      </div>
    );
  }
  const active = run.status === 'RUNNING';
  const elapsed = active && run.started_at
    ? Math.max(0, Math.round((Date.now() - new Date(run.started_at).getTime()) / 1000))
    : run.duration_seconds ?? 0;
  return (
    <div className="agent-activity">
      <div className="row-flex">
        <span className={active ? 'dot warn' : 'dot'} aria-hidden="true" />
        <b>{active ? 'Working' : run.status}</b>
        <span className="small muted">{run.agent_name.replace(/_/g, ' ')}</span>
        {run.stage && <span className="chip">{run.stage}</span>}
      </div>
      <div className="small muted" style={{marginTop: 4}}>
        {active
          ? `Running for ${elapsed}s · ${run.items_processed} items processed`
          : `Finished ${formatRelative(run.finished_at)} · ${run.items_processed} items`}
      </div>
      {run.error && run.status !== 'RETRY_SCHEDULED' && (
        <div className="small error" style={{marginTop: 4}} title={run.error}>{run.error.slice(0, 120)}</div>
      )}
      <Link className="link small" to={`/runs/${run.id}`} style={{marginTop: 6, display: 'inline-block'}}>
        Inspect run #{run.id} →
      </Link>
    </div>
  );
}

// ---- System status (spec §7) --------------------------------------------------------
export function SystemStatus() {
  const {rows} = useSystemStatus();
  const feed = useActivityFeed();
  const runs = feed.data?.runs ?? [];
  const workerActive = runs.some((r) => r.status === 'RUNNING');
  const schedulerSeen = runs.some((r) => r.trigger === 'schedule');
  const extra: {label: string; state: 'operational' | 'degraded' | 'offline' | 'unknown'; detail: string}[] = [
    {
      label: 'Worker',
      state: workerActive ? 'operational' : runs.length ? 'operational' : 'unknown',
      detail: workerActive ? 'Active — processing jobs' : runs.length ? 'Idle' : 'No jobs observed',
    },
    {
      label: 'Scheduler',
      state: schedulerSeen ? 'operational' : 'unknown',
      detail: schedulerSeen ? 'Scheduled runs observed' : 'No scheduled runs yet',
    },
  ];
  return (
    <div className="system-status" aria-label="System status">
      <div className="section-title">System status</div>
      {[...rows, ...extra].map((r) => (
        <div className="status-row" key={r.label}>
          <span className="small" style={{width: 110, display: 'inline-block'}}>{r.label}</span>
          <span className={`dot ${r.state === 'operational' ? '' : r.state === 'degraded' ? 'warn' : 'off'}`} aria-hidden="true" />
          <span className="small muted" title={r.detail}>{r.detail || r.state}</span>
        </div>
      ))}
    </div>
  );
}

// ---- Notification center (spec §68/§69) ---------------------------------------------
export function NotificationCenter() {
  const {notifications, unread, markRead, markAllRead} = useNotifications();
  return (
    <div className="notif-wrap">
      <button className="btn-ghost notif-bell" aria-label={`Notifications (${unread} unread)`} onClick={markAllRead}>
        🔔{unread > 0 && <span className="notif-count">{unread}</span>}
      </button>
      {unread > 0 && (
        <div className="notif-pop" role="region" aria-label="Notifications">
          <div className="notif-head">
            <b>Notifications</b>
            <button className="btn-ghost small-btn" onClick={markAllRead}>Mark all read</button>
          </div>
          <div className="notif-list">
            {notifications.filter((n) => !n.read).slice(0, 8).map((n) => (
              <div key={n.id} className={`notif-item ${n.kind}`}>
                <div className="small" style={{fontWeight: 600}}>{n.title}</div>
                {n.detail && <div className="small muted">{n.detail}</div>}
                <div className="row-flex" style={{marginTop: 6}}>
                  {n.link && <Link className="link small" to={n.link} onClick={() => markRead(n.id)}>Open →</Link>}
                  <button className="btn-ghost small-btn" onClick={() => markRead(n.id)}>Dismiss</button>
                </div>
              </div>
            ))}
          </div>
        </div>
      )}
    </div>
  );
}

// ---- Reusable "why this opportunity" (spec §84) ---------------------------------------
export function WhyThisOpportunity({checks, confidence}: {checks: {label: string; ok: boolean}[]; confidence?: number | null}) {
  return (
    <div className="why-card">
      <div className="section-title">Why this opportunity?</div>
      {checks.map((c) => (
        <div className="mini-stat" key={c.label}>
          <span className="small">{c.ok ? '✓' : '·'} {c.label}</span>
          <span className={c.ok ? 'ok' : 'muted'}>{c.ok ? 'Yes' : 'No'}</span>
        </div>
      ))}
      {confidence !== null && confidence !== undefined && (
        <div className="row-flex" style={{marginTop: 8}}>
          <span className="small muted">Overall confidence</span>
          <ConfidenceBadge value={confidence} />
        </div>
      )}
    </div>
  );
}

export function PageIntro({title, sub, children}: {title: string; sub?: ReactNode; children?: ReactNode}) {
  return (
    <div className="page-intro">
      <h2 style={{margin: 0}}>{title}</h2>
      {sub && <div className="small muted" style={{marginTop: 4}}>{sub}</div>}
      {children && <div className="row-flex" style={{marginTop: 10}}>{children}</div>}
    </div>
  );
}

export {SectionTitle};
