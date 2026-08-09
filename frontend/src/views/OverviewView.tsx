import {Link} from 'react-router-dom';
import {useQuery} from '@tanstack/react-query';
import {getDailyReport, getOverview, listLeads, listOpportunities} from '../api';
import {formatCurrency, formatRelative, isUrgentWithin} from '../utils/format';
import {isPositiveReply, serviceLabel} from '../utils/config';
import {Card, MetricCard, ScoreBadge, SectionTitle, LoadingBlock, EmptyState} from '../components/ui';
import {PipelineFunnel, RepliesOverTimeChart} from '../charts';
import {AgentActivity, PageIntro} from '../components/panels';
import {useActivityFeed} from '../realtime';
export default function OverviewView() {
  const overview = useQuery({queryKey: ['overview'], queryFn: ({signal}) => getOverview({signal})});
  const report = useQuery({queryKey: ['report'], queryFn: ({signal}) => getDailyReport({signal})});
  const topLeads = useQuery({queryKey: ['leads-top'], queryFn: ({signal}) => listLeads({pageSize: 5}, {signal})});
  const opps = useQuery({queryKey: ['opportunities'], queryFn: ({signal}) => listOpportunities({signal})});
  const activity = useActivityFeed();

  if (overview.isLoading) return <LoadingBlock label="Loading command center…" />;
  if (overview.isError) {
    return (
      <div className="card">
        <div className="section-title">Overview</div>
        <EmptyState
          title="Unable to load the overview"
          hint={(overview.error as Error)?.message || 'The server returned an error.'}
        />
      </div>
    );
  }
  const data = overview.data!;
  const t = data.totals;

  // ---- What needs attention now (real data only) ----
  const urgent = (opps.data?.opportunities ?? []).filter(
    (o) => o.deadline_status === 'CRITICAL' || o.deadline_status === 'URGENT' || isUrgentWithin(o.deadline, 72),
  );
  const failedRuns = (activity.data?.runs ?? []).filter((r) => r.status === 'FAILED' || r.status === 'RETRY_SCHEDULED');
  const positiveReplies = (activity.data?.responses ?? []).filter((r) => isPositiveReply(r.classification));

  const attention: {tone: string; text: string; link?: string}[] = [
    ...urgent.map((o) => ({
      tone: 'r',
      text: `${o.type} closes soon — ${o.title.slice(0, 70)}${o.deadline ? ` (${formatRelative(o.deadline)})` : ''}`,
      link: '/opportunities',
    })),
    ...failedRuns.map((r) => ({
      tone: 'o',
      text: `Agent run ${r.status === 'FAILED' ? 'failed' : 'rate-limited'} — ${r.agent_name.replace(/_/g, ' ')}`,
      link: `/runs/${r.id}`,
    })),
    ...positiveReplies.map((r) => ({
      tone: 'g',
      text: `Positive reply (${r.classification.replace(/_/g, ' ').toLowerCase()}) — ${r.raw_text.slice(0, 70)}`,
      link: r.lead_id ? `/leads/${r.lead_id}` : '/conversations',
    })),
  ].slice(0, 6);

  const highPriority = Object.values(report.data?.high_priority ?? {}).reduce((a, b) => a + b, 0);

  return (
    <>
      <PageIntro
        title="Command center"
        sub="Updated live from the agent database — numbers, signals and runs refresh automatically."
      />

      <div className="grid g-cards" style={{marginTop: 14}}>
        <MetricCard label="High-priority opportunities" value={highPriority} tone="gold" />
        <MetricCard label="New qualified leads today" value={report.data?.new_qualified_opportunities ?? 0} tone="green" />
        <MetricCard label="Positive replies" value={t.positive_replies} tone="green" />
        <MetricCard label="Meetings / proposals" value={t.meetings} />
        <MetricCard label="Pipeline value" value={formatCurrency(t.pipeline_estimated_value, t.pipeline_currency)} tone="gold" />
        <div className="card">
          <div className="big" style={{color: 'var(--accent)'}}>●</div>
          <div className="label">Agent status</div>
          <AgentActivity />
        </div>
      </div>

      <div className="grid g-2" style={{marginTop: 14}}>
        <Card>
          <SectionTitle>What needs attention now</SectionTitle>
          {attention.length === 0 && <EmptyState title="Nothing needs attention" hint="No urgent deadlines, failed runs or unread positive replies right now." />}
          {attention.map((a, i) => (
            <div key={i} className="attention-row">
              <span className={`dot ${a.tone === 'r' ? 'off' : a.tone === 'o' ? 'warn' : ''}`} aria-hidden="true" />
              {a.link ? <Link className="link small" to={a.link}>{a.text}</Link> : <span className="small">{a.text}</span>}
            </div>
          ))}
        </Card>

        <Card>
          <SectionTitle>Agent activity</SectionTitle>
          <AgentActivity />
          <div className="small muted" style={{marginTop: 10}}>
            Recent: {(activity.data?.runs ?? []).slice(0, 4).map((r) => r.agent_name.replace(/_/g, ' ')).join(', ') || 'no runs yet'}
          </div>
          <Link className="link small" to="/agent" style={{display: 'inline-block', marginTop: 8}}>Open the agent control center →</Link>
        </Card>
      </div>

      <div className="grid g-2" style={{marginTop: 14}}>
        <Card>
          <SectionTitle>Top opportunities</SectionTitle>
          {(topLeads.data?.items ?? []).length === 0 && <EmptyState title="No leads yet" hint="The agent creates leads after the first research cycle." />}
          {(topLeads.data?.items ?? []).map((l) => (
            <div className="mini-stat" key={l.id}>
              <Link className="link" to={`/leads/${l.id}`} style={{fontWeight: 600}}>
                {l.title}
                <div className="small muted">{serviceLabel(l.service_offer)}{l.priority ? ` · ${l.priority}` : ''}</div>
              </Link>
              <ScoreBadge score={l.lead_score} />
            </div>
          ))}
        </Card>

        <Card>
          <SectionTitle>Strategy learning</SectionTitle>
          <div className="kv">
            <dt>Top market</dt><dd>{report.data?.top_market || '—'}</dd>
            <dt>Top-performing signal</dt><dd>{report.data?.top_signal || '—'}</dd>
            <dt>Researched today</dt><dd>{report.data?.research_completed ?? 0} organizations</dd>
            <dt>Outreach sent today</dt><dd>{report.data?.outreach_sent_today ?? 0}</dd>
            <dt>Replies today</dt><dd>{report.data?.replies_today ?? 0} ({report.data?.positive_replies_today ?? 0} positive)</dd>
          </div>
          <Link className="link small" to="/reports" style={{display: 'inline-block', marginTop: 8}}>Full daily report →</Link>
        </Card>
      </div>

      <div className="grid g-2" style={{marginTop: 14}}>
        <Card>
          <SectionTitle>Pipeline funnel</SectionTitle>
          <PipelineFunnel pipeline={data.pipeline} />
        </Card>
        <Card>
          <SectionTitle>Replies over time (14 days)</SectionTitle>
          <RepliesOverTimeChart days={data.replies_by_day || []} />
        </Card>
      </div>
    </>
  );
}
