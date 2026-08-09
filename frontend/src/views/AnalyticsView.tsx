import {useQuery} from '@tanstack/react-query';
import {getOverview, listLeads} from '../api';
import {formatCurrency} from '../utils/format';
import {serviceLabel, STAGES} from '../utils/config';
import {Card, EmptyState, LoadingBlock, SectionTitle} from '../components/ui';
import {PipelineFunnel, ScoreDistributionChart, RepliesOverTimeChart} from '../charts';
import {PageIntro} from '../components/panels';

export default function AnalyticsView() {
  const overview = useQuery({queryKey: ['overview'], queryFn: ({signal}) => getOverview({signal})});
  const leads = useQuery({queryKey: ['leads-score'], queryFn: ({signal}) => listLeads({pageSize: 200}, {signal})});

  if (overview.isLoading) return <LoadingBlock label="Loading analytics…" />;
  if (overview.isError) return <Card><EmptyState title="Unable to load analytics" hint={(overview.error as Error)?.message} /></Card>;

  const data = overview.data!;
  const t = data.totals;

  // Conversion between consecutive funnel stages (real pipeline counts).
  const stages = STAGES.filter((s) => s !== 'WON' && s !== 'LOST');
  const conversion = stages.map((s, i) => {
    const n = data.pipeline[s] || 0;
    const prev = i > 0 ? data.pipeline[stages[i - 1]] || 0 : null;
    return {stage: s, count: n, pctOfPrev: prev && prev > 0 ? Math.round((n / prev) * 100) : null};
  });

  const businessOutcomes = [
    {label: 'Qualified (≥60)', value: t.qualified},
    {label: 'Contacted', value: data.pipeline['CONTACTED'] || 0},
    {label: 'Engaged', value: t.engaged},
    {label: 'Meetings / proposals', value: t.meetings},
    {label: 'Won', value: t.won},
  ];
  const outcomes = businessOutcomes.map((b, i) => {
    const prev = businessOutcomes[i - 1]?.value;
    return {...b, pct: prev && prev > 0 ? Math.round((b.value / prev) * 100) : null};
  });

  return (
    <>
      <PageIntro title="Analytics" sub="Conversion rates and outcomes computed from the live pipeline — every number is backend data." />
      <div className="grid g-2" style={{marginTop: 14}}>
        <Card>
          <SectionTitle>Business outcomes</SectionTitle>
          {outcomes.map((o) => (
            <div className="mini-stat" key={o.label}>
              <span>{o.label}</span>
              <span>
                <b>{o.value}</b>
                {o.pct !== null && <span className="small muted"> · {o.pct}% of previous</span>}
              </span>
            </div>
          ))}
          <div className="small muted" style={{marginTop: 10}}>
            Pipeline value: <b>{formatCurrency(t.pipeline_estimated_value, t.pipeline_currency)}</b>
            {t.pipeline_by_currency && Object.keys(t.pipeline_by_currency).length > 1 && (
              <span> (by currency: {Object.entries(t.pipeline_by_currency).map(([c, v]) => `${c} ${formatCurrency(v, c)}`).join(', ')})</span>
            )}
          </div>
        </Card>

        <Card>
          <SectionTitle>Funnel conversion (stage → stage)</SectionTitle>
          {conversion.map((c) => (
            <div className="mini-stat" key={c.stage}>
              <span className="small">{c.stage}</span>
              <span className="small">
                {c.count}{c.pctOfPrev !== null ? ` · ${c.pctOfPrev}% of previous` : ''}
              </span>
            </div>
          ))}
        </Card>
      </div>

      <div className="grid g-2" style={{marginTop: 14}}>
        <Card>
          <SectionTitle>Pipeline funnel</SectionTitle>
          <PipelineFunnel pipeline={data.pipeline} />
        </Card>
        <Card>
          <SectionTitle>Leads by business area</SectionTitle>
          {Object.keys(data.by_area).length === 0 && <EmptyState title="No qualified leads yet" />}
          {Object.entries(data.by_area).map(([k, v]) => (
            <div className="mini-stat" key={k}>
              <span>{serviceLabel(k)}</span><span><b>{v}</b></span>
            </div>
          ))}
        </Card>
      </div>

      <div className="grid g-2" style={{marginTop: 14}}>
        <Card>
          <SectionTitle>Lead score distribution</SectionTitle>
          <ScoreDistributionChart leads={leads.data?.items ?? []} />
        </Card>
        <Card>
          <SectionTitle>Replies over time (14 days)</SectionTitle>
          <RepliesOverTimeChart days={data.replies_by_day || []} />
        </Card>
      </div>
    </>
  );
}
