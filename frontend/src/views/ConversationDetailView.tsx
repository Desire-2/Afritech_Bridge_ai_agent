import {Link, useParams} from 'react-router-dom';
import {useQuery} from '@tanstack/react-query';
import {getConversation} from '../api';
import {formatDateTime} from '../utils/format';
import {Card, Chip, ConfidenceBadge, EmptyState, ErrorState, LoadingBlock, SectionTitle, FactBadge} from '../components/ui';
import {Breadcrumbs} from '../components/panels';

/** Presentation-level next action derived from the backend's classification
 * (spec §34/§35). The classification itself is backend data. */
function nextActionFor(classification: string): {action: string; timing: string} {
  switch (classification.toUpperCase()) {
    case 'MEETING_REQUEST':
      return {action: 'Schedule the discovery meeting and confirm the time', timing: 'Immediately'};
    case 'REQUEST_FOR_PROPOSAL':
    case 'REQUEST_FOR_INFORMATION':
      return {action: 'Send the requested proposal / information', timing: 'Within 24 hours'};
    case 'PRICE_REQUEST':
      return {action: 'Share the approved price guidance (never invent numbers)', timing: 'Within 24 hours'};
    case 'NEGOTIATION':
      return {action: 'Continue negotiation within approved terms', timing: '1–2 days'};
    case 'INTERESTED':
    case 'POSITIVE':
      return {action: 'Move to a discovery meeting or proposal', timing: '1–2 days'};
    case 'BUDGET_ISSUE':
      return {action: 'Nurture — follow up when their budget cycle opens', timing: 'Per their stated budget period'};
    case 'NOT_INTERESTED':
      return {action: 'Stop outreach; record the reason', timing: '—'};
    default:
      return {action: 'Review the reply and decide the next step', timing: '1–3 days'};
  }
}

export default function ConversationDetailView() {
  const {id} = useParams<{id: string}>();
  const convId = Number(id);
  const query = useQuery({
    queryKey: ['conversation', convId],
    queryFn: ({signal}) => getConversation(convId, {signal}),
    enabled: Number.isFinite(convId),
  });

  if (query.isLoading) return <LoadingBlock label="Loading conversation…" />;
  if (query.isError || !query.data) {
    return <Card><ErrorState message={(query.error as Error)?.message || 'Conversation not found'} /></Card>;
  }
  const conv = query.data;

  const thread = [
    ...(conv.messages ?? []).map((m) => ({
      key: `m-${m.id}`,
      kind: m.direction === 'inbound' ? 'inbound' : 'outbound',
      who: m.direction === 'inbound' ? 'Contact' : 'Agent',
      subject: m.subject || null,
      body: m.body || '',
      at: m.sent_at || m.created_at,
      meta: `${m.status}${m.direction === 'outbound' ? ' · outbound' : ''}`,
    })),
    ...(conv.responses ?? []).map((r) => ({
      key: `r-${r.id}`,
      kind: 'ai',
      who: 'AI interpretation',
      subject: r.classification.replace(/_/g, ' ').toLowerCase(),
      body: r.raw_text,
      at: r.created_at,
      meta: `${r.classification}`,
    })),
  ].sort((a, b) => (a.at || '').localeCompare(b.at || ''));

  const lastResponse = (conv.responses ?? [])[conv.responses.length - 1];

  return (
    <>
      <Breadcrumbs items={[{label: 'Overview', to: '/overview'}, {label: 'Conversations', to: '/conversations'}, {label: conv.subject || `Conversation #${conv.id}`}]} />
      <Card style={{marginTop: 12}}>
        <div className="row-flex" style={{justifyContent: 'space-between'}}>
          <div>
            <h2 style={{margin: 0}}>{conv.subject || '(no subject)'}</h2>
            <div className="row-flex" style={{marginTop: 6}}>
              <Chip tone={conv.status === 'ACTIVE' ? 'g' : conv.status === 'CLOSED' ? 'r' : ''}>{conv.status}</Chip>
              <Chip>{conv.channel}</Chip>
              {conv.lead ? (
                <Link className="link small" to={`/leads/${conv.lead.id}`}>{conv.lead_title || `Lead #${conv.lead.id}`} ↗</Link>
              ) : conv.lead_id ? (
                <Link className="link small" to={`/leads/${conv.lead_id}`}>Lead #{conv.lead_id} ↗</Link>
              ) : null}
            </div>
          </div>
          <div className="small muted">
            Last message {formatDateTime(conv.last_message_at)}
          </div>
        </div>
      </Card>

      <div className="grid g-2" style={{marginTop: 14}}>
        <Card>
          <SectionTitle>Thread</SectionTitle>
          {thread.length === 0 && <EmptyState title="No messages recorded" />}
          {thread.map((t) => (
            <div key={t.key} className={`thread-row ${t.kind}`}>
              <div className="row-flex" style={{justifyContent: 'space-between'}}>
                <b className="small">{t.who}</b>
                <span className="small muted">{t.meta}</span>
              </div>
              {t.subject && <div className="small muted" style={{marginTop: 2}}>{t.subject}</div>}
              {t.body && <div className="small" style={{marginTop: 4, whiteSpace: 'pre-wrap'}}>{t.body.slice(0, 800)}</div>}
              <div className="small muted" style={{marginTop: 4, opacity: 0.75}}>{formatDateTime(t.at)}</div>
            </div>
          ))}
        </Card>

        <Card>
          <SectionTitle>AI interpretation</SectionTitle>
          {!lastResponse && <EmptyState title="No reply classified yet" hint="Inbound replies are classified by the conversation agent." />}
          {lastResponse && (
            <>
              <div className="row-flex">
                <FactBadge claimType="FACT" />
                <Chip tone="b">{lastResponse.classification.replace(/_/g, ' ').toLowerCase()}</Chip>
                <ConfidenceBadge value={lastResponse.confidence} />
              </div>
              <p className="small muted" style={{marginTop: 8}}>
                Classification confidence comes from the backend conversation agent.
              </p>
              <div className="rec-card" style={{marginTop: 10}}>
                <div className="section-title">Recommended next action</div>
                <div style={{fontWeight: 700}}>{nextActionFor(lastResponse.classification).action}</div>
                <div className="small muted" style={{marginTop: 6}}>
                  Suggested timing: {nextActionFor(lastResponse.classification).timing}
                </div>
              </div>
              {lastResponse.action_taken && (
                <div className="small muted" style={{marginTop: 8}}>
                  Action taken by the agent: {lastResponse.action_taken}
                </div>
              )}
            </>
          )}
        </Card>
      </div>
    </>
  );
}
