import {Link, useParams} from 'react-router-dom';
import {useQuery} from '@tanstack/react-query';
import {getLead} from '../api';
import {formatCurrency, formatDateTime} from '../utils/format';
import {serviceLabel, stageClass} from '../utils/config';
import {Card, Chip, ConfidenceBadge, EmptyState, ErrorState, LoadingBlock, ScoreBadge, SectionTitle, FactBadge} from '../components/ui';
import {EvidenceCard, SignalList, ReasoningBlock} from '../components/EvidenceCard';
import {ScoreBreakdown, RecommendationCard, Breadcrumbs, LeadScoreHeader} from '../components/panels';

export default function LeadDetailView() {
  const {id} = useParams<{id: string}>();
  const leadId = Number(id);
  const query = useQuery({
    queryKey: ['lead', leadId],
    queryFn: ({signal}) => getLead(leadId, {signal}),
    enabled: Number.isFinite(leadId),
  });

  if (query.isLoading) return <LoadingBlock label="Loading lead intelligence…" />;
  if (query.isError || !query.data) {
    return <Card><ErrorState message={(query.error as Error)?.message || 'Lead not found'} /></Card>;
  }
  const lead = query.data;
  const conf = (lead.confidence_report || {}) as Record<string, unknown>;

  return (
    <>
      <Breadcrumbs items={[{label: 'Overview', to: '/overview'}, {label: 'Leads', to: '/leads'}, {label: `Lead #${lead.id}`}]} />
      <Card style={{marginTop: 12}}>
        <div className="row-flex" style={{justifyContent: 'space-between', alignItems: 'flex-start'}}>
          <div>
            <h2 style={{margin: 0}}>{lead.title}</h2>
            <div className="row-flex" style={{marginTop: 8}}>
              <Chip tone="b">{serviceLabel(lead.service_offer)}</Chip>
              <span className={stageClass(lead.stage)}>{lead.stage}</span>
              <Chip>{lead.priority || '—'}</Chip>
              {lead.validation_status && <Chip>{lead.validation_status}</Chip>}
              {lead.organization && (
                <Link className="link small" to={`/organizations/${lead.organization.id}`}>
                  {lead.organization.name} ↗
                </Link>
              )}
            </div>
          </div>
          <LeadScoreHeader lead={lead} />
        </div>
        <div className="kv" style={{marginTop: 12}}>
          <dt>Est. value</dt><dd>{formatCurrency(lead.estimated_value, lead.estimated_value_currency)}</dd>            {lead.value_estimate_note && (
              <><dt>Value note</dt><dd className="small muted">{lead.value_estimate_note}</dd></>
            )}
          <dt>Created</dt><dd>{formatDateTime(lead.created_at)} (Kigali)</dd>
        </div>
      </Card>

      <div className="grid g-2" style={{marginTop: 14}}>
        <Card>
          <RecommendationCard lead={lead} />
          <ScoreBreakdown breakdown={lead.score_breakdown} />
        </Card>
        <Card>
          <SectionTitle>Confidence report</SectionTitle>
          <div className="kv">
            {Object.entries(conf)
              .filter(([k]) => k !== 'source_detail')
              .map(([k, v]) => (
                <span key={k} style={{display: 'contents'}}>
                  <dt>{k.replace(/_/g, ' ')}</dt>
                  <dd>{typeof v === 'number' ? <ConfidenceBadge value={v as number} /> : String(v)}</dd>
                </span>
              ))}
          </div>
          <SectionTitle>Reasoning summary</SectionTitle>
          <ReasoningBlock
            evidence={lead.evidence}
            signals={lead.signals}
            hypothesis={lead.opportunity_summary}
            hypothesisNote="opportunity hypothesis formed from the evidence"
          />
        </Card>
      </div>

      <Card style={{marginTop: 14}}>
        <EvidenceCard evidence={lead.evidence} />
        <SignalList signals={lead.signals} />
      </Card>

      <div className="grid g-2" style={{marginTop: 14}}>
        <Card>
          <SectionTitle>Timeline</SectionTitle>
          {lead.timeline.length === 0 && <EmptyState title="No timeline events yet" />}
          {lead.timeline.map((ev, i) => (
            <div className="tl-item" key={i}>
              <span className="tl-dot" />
              <div>
                <div className="tl-event">{ev.event_type}</div>
                <div className="small muted">{ev.detail}</div>
                <div className="small muted" style={{opacity: 0.7}}>{formatDateTime(ev.created_at)}</div>
              </div>
            </div>
          ))}
        </Card>
        <Card>
          <SectionTitle>Messages</SectionTitle>
          {(lead.messages || []).length === 0 && <EmptyState title="No messages yet" />}
          {(lead.messages || []).map((m) => (
            <div className="mini-stat" key={m.id}>
              <span>
                <Chip tone={m.direction === 'inbound' ? 'b' : ''}>{m.direction}</Chip>{' '}
                {m.subject || '—'}
              </span>
              <span className="small muted">{m.status} · {formatDateTime(m.sent_at)}</span>
            </div>
          ))}
          {lead.organization && (
            <>
              <SectionTitle>Organization</SectionTitle>
              <div className="kv">
                <dt>Name</dt><dd>{lead.organization.name}</dd>
                {lead.organization.country && (
                  <><dt>Country</dt><dd>{lead.organization.country}</dd></>
                )}
                {lead.organization.website && (
                  <>
                    <dt>Website</dt>
                    <dd><a className="link" href={lead.organization.website} target="_blank" rel="noopener noreferrer">{lead.organization.website}</a></dd>
                  </>
                )}
                <dt>Contacts</dt>
                <dd>
                  {(lead.organization.contacts || []).map((c) => (
                    <Chip key={c.id} tone={c.email_verified ? 'g' : ''}>
                      {c.full_name || c.email || c.role || 'contact'}
                      {c.email_verified ? ' ✓' : ''}
                    </Chip>
                  ))}
                  {(lead.organization.contacts || []).length === 0 && <span className="small muted">None found</span>}
                </dd>
              </div>
            </>
          )}
        </Card>
      </div>
    </>
  );
}
