import {useQuery} from '@tanstack/react-query';
import {getDailyReport, getOverview} from '../api';
import {formatDateTime, formatCurrency} from '../utils/format';
import {serviceLabel} from '../utils/config';
import {Card, ConfidenceBadge, EmptyState, LoadingBlock, MetricCard, SectionTitle} from '../components/ui';
import {ScoreBreakdown, PageIntro} from '../components/panels';

const AREA_LABELS: Record<string, string> = {
  software: 'Software development',
  training: 'Tech education',
  job_placement: 'Job placement',
  rural_digital_skills: 'Rural digital skills',
  partnership: 'Partnerships',
  consulting: 'Consulting',
};

export default function ReportsView() {
  const report = useQuery({queryKey: ['report'], queryFn: ({signal}) => getDailyReport({signal})});
  const overview = useQuery({queryKey: ['overview'], queryFn: ({signal}) => getOverview({signal})});

  if (report.isLoading) return <LoadingBlock label="Generating report…" />;
  if (report.isError) {
    return <Card><EmptyState title="Unable to load the report" hint={(report.error as Error)?.message} /></Card>;
  }
  const r = report.data!;
  const t = overview.data?.totals;

  return (
    <>
      <PageIntro
        title="Daily intelligence report"
        sub="Executive briefing generated from the agent's live database — not a static document."
      />

      <div className="grid g-cards" style={{marginTop: 14}}>
        <MetricCard label="Organizations researched today" value={r.research_completed} />
        <MetricCard label="New qualified opportunities" value={r.new_qualified_opportunities} tone="green" />
        <MetricCard label="Outreach sent today" value={r.outreach_sent_today} />
        <MetricCard label="Replies today" value={`${r.replies_today} (${r.positive_replies_today} positive)`} />
        <MetricCard label="Meetings today" value={r.meetings_today} />
        {t && <MetricCard label="Pipeline value" value={formatCurrency(t.pipeline_estimated_value, t.pipeline_currency)} tone="gold" />}
      </div>

      <div className="grid g-2" style={{marginTop: 14}}>
        <Card>
          <SectionTitle>High-priority opportunities by service</SectionTitle>
          {Object.keys(r.high_priority).length === 0 && <EmptyState title="No high-priority leads yet" />}
          {Object.entries(r.high_priority).map(([k, v]) => (
            <div className="mini-stat" key={k}>
              <span>{AREA_LABELS[k] || serviceLabel(k)}</span><span><b>{v}</b></span>
            </div>
          ))}
        </Card>
        <Card>
          <SectionTitle>Market intelligence</SectionTitle>
          <div className="kv">
            <dt>Top market</dt><dd>{r.top_market || '—'}</dd>
            <dt>Top-performing signal</dt><dd>{r.top_signal || '—'}</dd>
            <dt>Generated</dt><dd>{formatDateTime(r.generated_at)} (Kigali)</dd>
          </div>
        </Card>
      </div>

      {r.most_promising_opportunity && (
        <Card style={{marginTop: 14}}>
          <SectionTitle>Executive signal — most promising opportunity</SectionTitle>
          <div className="kv">
            <dt>Organization</dt><dd><b>{r.most_promising_opportunity.organization}</b></dd>
            <dt>Score</dt><dd><b style={{color: 'var(--accent)'}}>{r.most_promising_opportunity.score}</b> / 100</dd>
            <dt>Service</dt><dd>{serviceLabel(r.most_promising_opportunity.service)}</dd>
            <dt>Why it matters</dt><dd>{r.most_promising_opportunity.why}</dd>
          </div>
          <ScoreBreakdown breakdown={r.most_promising_opportunity.breakdown} />
        </Card>
      )}
    </>
  );
}
