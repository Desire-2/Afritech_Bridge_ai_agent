import {Link} from 'react-router-dom';
import {useQuery} from '@tanstack/react-query';
import {listLeads, listOpportunities} from '../api';
import {Signal, Lead} from '../types';
import {formatRelative, pct} from '../utils/format';
import {serviceLabel} from '../utils/config';
import {Card, EmptyState, LoadingBlock, SectionTitle, ScoreBadge, ConfidenceBadge} from '../components/ui';
import {signalInfo} from '../components/EvidenceCard';
import {PageIntro} from '../components/panels';

interface FlatSignal {
  lead: Lead;
  signal: Signal;
}

export default function IntelligenceView() {
  const leads = useQuery({queryKey: ['leads-intel'], queryFn: ({signal}) => listLeads({pageSize: 100}, {signal})});
  const opps = useQuery({queryKey: ['opportunities'], queryFn: ({signal}) => listOpportunities({signal})});

  if (leads.isLoading) return <LoadingBlock label="Loading intelligence…" />;

  const all: FlatSignal[] = [];
  for (const l of leads.data?.items ?? []) {
    for (const s of l.signals ?? []) {
      all.push({lead: l, signal: s});
    }
  }
  const byType = new Map<string, FlatSignal[]>();
  for (const f of all) {
    const key = (f.signal.signal_type || 'GENERAL').toUpperCase();
    if (!byType.has(key)) byType.set(key, []);
    byType.get(key)!.push(f);
  }
  const groups = [...byType.entries()].sort((a, b) => b[1].length - a[1].length);
  const urgentOpps = (opps.data?.opportunities ?? []).filter((o) => o.deadline_status === 'CRITICAL' || o.deadline_status === 'URGENT');

  return (
    <>
      <PageIntro
        title="Opportunity intelligence"
        sub={`${all.length} signals detected across ${leads.data?.items.length ?? 0} leads — from the agent's live research.`}
      />

      {urgentOpps.length > 0 && (
        <Card style={{marginTop: 14, borderColor: 'rgba(248,113,113,0.5)'}}>
          <SectionTitle>Urgent deadlines</SectionTitle>
          {urgentOpps.map((o) => (
            <div className="mini-stat" key={o.id}>
              <Link className="link" to="/opportunities">{o.type} — {o.title}</Link>
              <span className="small muted">{o.deadline_status} · {formatRelative(o.deadline)}</span>
            </div>
          ))}
        </Card>
      )}

      <div className="grid g-cards" style={{marginTop: 14}}>
        {groups.length === 0 && (
          <Card>
            <EmptyState
              title="No signals yet"
              hint="The agent records opportunity signals (funding, hiring, training needs…) during research."
            />
          </Card>
        )}
        {groups.map(([type, list]) => {
          const info = signalInfo(type);
          return (
            <Card key={type}>
              <div className="row-flex">
                <span className={`chip ${info.tone}`}>{info.label}</span>
                <span className="small muted">{list.length} lead{list.length === 1 ? '' : 's'}</span>
              </div>
              <div className="signal-card-list">
                {list.slice(0, 4).map((f) => (
                  <div key={f.lead.id} className="signal-card">
                    <Link className="link" to={`/leads/${f.lead.id}`} style={{fontWeight: 600}}>
                      {f.lead.title}
                    </Link>
                    <div className="small muted">{serviceLabel(f.lead.service_offer)}</div>
                    {f.signal.evidence && <div className="small" style={{marginTop: 4}}>{f.signal.evidence}</div>}
                    <div className="row-flex" style={{marginTop: 6}}>
                      {typeof f.signal.confidence === 'number' && <ConfidenceBadge value={f.signal.confidence} />}
                      {f.signal.detected_at && <span className="small muted">{formatRelative(f.signal.detected_at)}</span>}
                      {(f.lead.evidence?.length ?? 0) > 0 && (
                        <span className="small muted">{f.lead.evidence!.length} source{f.lead.evidence!.length === 1 ? '' : 's'}</span>
                      )}
                    </div>
                    <ScoreBadge score={f.lead.lead_score} />
                  </div>
                ))}
              </div>
            </Card>
          );
        })}
      </div>
      <p className="small muted" style={{marginTop: 14}}>
        Every signal shown here is stored by the agent with its source, confidence and detection time — no simulated data.
      </p>
    </>
  );
}
