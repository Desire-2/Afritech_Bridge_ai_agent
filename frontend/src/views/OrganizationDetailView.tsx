import {Link, useParams} from 'react-router-dom';
import {useQuery} from '@tanstack/react-query';
import {getOrganization} from '../api';
import {formatDateTime} from '../utils/format';
import {serviceLabel} from '../utils/config';
import {Card, Chip, ConfidenceBadge, EmptyState, ErrorState, LoadingBlock, ScoreBadge, SectionTitle} from '../components/ui';
import {EvidenceCard} from '../components/EvidenceCard';
import {Breadcrumbs} from '../components/panels';

export default function OrganizationDetailView() {
  const {id} = useParams<{id: string}>();
  const orgId = Number(id);
  const query = useQuery({
    queryKey: ['organization', orgId],
    queryFn: ({signal}) => getOrganization(orgId, {signal}),
    enabled: Number.isFinite(orgId),
  });

  if (query.isLoading) return <LoadingBlock label="Loading organization…" />;
  if (query.isError || !query.data) {
    return <Card><ErrorState message={(query.error as Error)?.message || 'Organization not found'} /></Card>;
  }
  const org = query.data;

  return (
    <>
      <Breadcrumbs items={[{label: 'Overview', to: '/overview'}, {label: 'Organizations', to: '/organizations'}, {label: org.name}]} />
      <Card style={{marginTop: 12}}>
        <h2 style={{margin: 0}}>{org.name}</h2>
        <div className="row-flex" style={{marginTop: 8}}>
          {org.country && <Chip>{org.country}</Chip>}
          {org.org_type && <Chip tone="b">{org.org_type}</Chip>}
          {org.industry && <Chip>{org.industry}</Chip>}
          {org.source && <Chip>{org.source}</Chip>}
          {org.is_demo && <Chip tone="o">demo</Chip>}
        </div>
        <div className="kv" style={{marginTop: 12}}>
          {org.website && (
            <span style={{display: 'contents'}}>
              <dt>Website</dt>
              <dd><a className="link" href={org.website} target="_blank" rel="noopener noreferrer">{org.website}</a></dd>
            </span>
          )}
          {org.domain && <span style={{display: 'contents'}}><dt>Domain</dt><dd>{org.domain}</dd></span>}
          {org.description && <span style={{display: 'contents'}}><dt>Summary</dt><dd className="small">{org.description}</dd></span>}
          <span style={{display: 'contents'}}><dt>Found</dt><dd>{formatDateTime(org.created_at)}</dd></span>
        </div>
      </Card>

      <div className="grid g-2" style={{marginTop: 14}}>
        <Card>
          <SectionTitle>Contacts ({org.contacts.length})</SectionTitle>
          {(org.contacts || []).length === 0 && <EmptyState title="No contacts yet" hint="The agent finds decision-makers during research." />}
          {(org.contacts || []).map((c) => (
            <div className="mini-stat" key={c.id}>
              <span>
                <b>{c.full_name || c.email || 'Contact'}</b>
                <div className="small muted">{c.role || c.role_type || ''}{c.is_primary ? ' · primary' : ''}</div>
                {c.email && <div className="small">{c.email}</div>}
              </span>
              <span className="small muted">
                {c.verification_state || 'UNKNOWN'}
                {typeof c.verification_confidence === 'number' && <ConfidenceBadge value={c.verification_confidence} />}
              </span>
            </div>
          ))}
          <Link className="link small" to="/contacts">All contacts →</Link>
        </Card>

        <Card>
          <SectionTitle>Opportunities / leads</SectionTitle>
          {(org.leads ?? []).length === 0 && <EmptyState title="No leads for this organization yet" />}
          {(org.leads ?? []).map((l) => (
            <div className="mini-stat" key={l.id}>
              <Link className="link" to={`/leads/${l.id}`} style={{fontWeight: 600}}>
                {l.title}
                <div className="small muted">{serviceLabel(l.service_offer)}</div>
              </Link>
              <ScoreBadge score={l.lead_score} />
            </div>
          ))}
        </Card>
      </div>

      <div className="grid g-2" style={{marginTop: 14}}>
        <Card>
          <SectionTitle>Research evidence</SectionTitle>
          {(org.evidence ?? []).length === 0 && <EmptyState title="No evidence recorded" />}
          <EvidenceCard evidence={org.evidence ?? []} />
        </Card>
        <Card>
          <SectionTitle>Conversations</SectionTitle>
          {(org.conversations ?? []).length === 0 && <EmptyState title="No conversations yet" />}
          {(org.conversations ?? []).map((c) => (
            <div className="mini-stat" key={c.id}>
              <Link className="link" to={c.lead_id ? `/leads/${c.lead_id}` : '/conversations'}>{c.subject || '—'}</Link>
              <span className="small muted">{c.status} · {c.channel}</span>
            </div>
          ))}
        </Card>
      </div>
    </>
  );
}
