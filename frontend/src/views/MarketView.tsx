import {useQuery} from '@tanstack/react-query';
import {getDailyReport, getOverview, listLeads} from '../api';
import {serviceLabel} from '../utils/config';
import {Card, EmptyState, LoadingBlock, SectionTitle} from '../components/ui';
import {PageIntro} from '../components/panels';

export default function MarketView() {
  const report = useQuery({queryKey: ['report'], queryFn: ({signal}) => getDailyReport({signal})});
  const overview = useQuery({queryKey: ['overview'], queryFn: ({signal}) => getOverview({signal})});
  const leads = useQuery({queryKey: ['leads-market'], queryFn: ({signal}) => listLeads({pageSize: 200}, {signal})});

  if (overview.isLoading) return <LoadingBlock label="Loading market intelligence…" />;

  const byCountry = new Map<string, number>();
  const bySignal = new Map<string, number>();
  for (const l of leads.data?.items ?? []) {
    if (l.country) byCountry.set(l.country, (byCountry.get(l.country) || 0) + 1);
    for (const s of l.signals ?? []) {
      const k = (s.signal_type || 'GENERAL').replace(/_/g, ' ').toLowerCase();
      bySignal.set(k, (bySignal.get(k) || 0) + 1);
    }
  }
  const topCountries = [...byCountry.entries()].sort((a, b) => b[1] - a[1]).slice(0, 8);
  const topSignals = [...bySignal.entries()].sort((a, b) => b[1] - a[1]).slice(0, 8);

  return (
    <>
      <PageIntro
        title="Market intelligence"
        sub="What the agent observes about the market. Only actual counts are shown — trends need history, so no fabricated percentages."
      />
      <div className="grid g-2" style={{marginTop: 14}}>
        <Card>
          <SectionTitle>Opportunities by country (leads)</SectionTitle>
          {topCountries.length === 0 && <EmptyState title="No country data yet" />}
          {topCountries.map(([c, n]) => (
            <div className="mini-stat" key={c}><span>{c}</span><span><b>{n}</b></span></div>
          ))}
        </Card>
        <Card>
          <SectionTitle>Signals observed</SectionTitle>
          {topSignals.length === 0 && <EmptyState title="No signals recorded yet" />}
          {topSignals.map(([s, n]) => (
            <div className="mini-stat" key={s}><span>{s}</span><span><b>{n}</b></span></div>
          ))}
        </Card>
      </div>

      <div className="grid g-2" style={{marginTop: 14}}>
        <Card>
          <SectionTitle>Demand by service</SectionTitle>
          {Object.keys(overview.data?.by_area ?? {}).length === 0 && <EmptyState title="No demand data yet" />}
          {Object.entries(overview.data?.by_area ?? {}).map(([k, v]) => (
            <div className="mini-stat" key={k}><span>{serviceLabel(k)}</span><span><b>{v}</b></span></div>
          ))}
        </Card>
        <Card>
          <SectionTitle>Agent's strategic view</SectionTitle>
          <div className="kv">
            <dt>Top market</dt><dd>{report.data?.top_market || '—'}</dd>
            <dt>Top-performing signal</dt><dd>{report.data?.top_signal || '—'}</dd>
          </div>
          <p className="small muted" style={{marginTop: 12}}>
            The agent learns from actual reply and meeting outcomes and adjusts its research priorities —
            see the learning view on this report page.
          </p>
        </Card>
      </div>
    </>
  );
}
