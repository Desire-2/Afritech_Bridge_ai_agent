import {useState} from 'react';
import {useQuery} from '@tanstack/react-query';
import {listOpportunities, getOpportunityDashboard} from '../api';
import {OpportunityItem} from '../types';
import {deadlineInfo, formatDateTime} from '../utils/format';
import {Card, Chip, EmptyState, LoadingBlock, SectionTitle} from '../components/ui';
import {Tabs} from '../components/controls';
import {PageIntro} from '../components/panels';

const TYPE_COLORS: Record<string, string> = {GRANT: 'g', TENDER: 'o', RFP: 'b', EOI: 'b'};
const KIND_TONE: Record<string, 'r' | 'o' | 'b' | 'g' | ''> = {
  CRITICAL: 'r', URGENT: 'o', ACTIVE: 'b', PLANNING: 'g', EXPIRED: '', UNKNOWN: '',
};

export default function OpportunitiesView() {
  const [tab, setTab] = useState('all');
  const opps = useQuery({queryKey: ['opportunities'], queryFn: ({signal}) => listOpportunities({signal})});
  const dash = useQuery({queryKey: ['opportunities-dash'], queryFn: ({signal}) => getOpportunityDashboard({signal})});

  if (opps.isLoading) return <LoadingBlock label="Loading opportunities…" />;

  const all = opps.data?.opportunities ?? [];
  const rank: Record<string, number> = {CRITICAL: 0, URGENT: 1, ACTIVE: 2, PLANNING: 3, UNKNOWN: 4, EXPIRED: 5};
  const filtered = tab === 'all' ? all : all.filter((o) => (o.deadline_status || 'UNKNOWN') === tab);
  const sorted = [...filtered].sort(
    (a, b) => (rank[a.deadline_status || 'UNKNOWN'] ?? 4) - (rank[b.deadline_status || 'UNKNOWN'] ?? 4),
  );

  const counts = {
    all: all.length,
    CRITICAL: all.filter((o) => o.deadline_status === 'CRITICAL').length,
    URGENT: all.filter((o) => o.deadline_status === 'URGENT').length,
    ACTIVE: all.filter((o) => o.deadline_status === 'ACTIVE').length,
    PLANNING: all.filter((o) => o.deadline_status === 'PLANNING').length,
    EXPIRED: all.filter((o) => o.deadline_status === 'EXPIRED').length,
  };

  return (
    <>
      <PageIntro
        title="Grants · Tenders · RFPs"
        sub="Deadline-aware opportunity intelligence. Critical and urgent opportunities sort to the top."
      />
      <Tabs
        tabs={[
          {key: 'all', label: 'All', count: counts.all},
          {key: 'CRITICAL', label: 'Critical', count: counts.CRITICAL},
          {key: 'URGENT', label: 'Urgent', count: counts.URGENT},
          {key: 'ACTIVE', label: 'Active', count: counts.ACTIVE},
          {key: 'PLANNING', label: 'Planning', count: counts.PLANNING},
          {key: 'EXPIRED', label: 'Expired', count: counts.EXPIRED},
        ]}
        active={tab}
        onChange={setTab}
      />

      <div className="grid g-2" style={{marginTop: 12}}>
        <Card>
          {sorted.length === 0 && <EmptyState title="No opportunities in this group yet" hint="Grants and tenders are discovered by the opportunity-intelligence agent." />}
          {sorted.map((o) => <OpportunityRow key={o.id} o={o} />)}
        </Card>
        <Card>
          <SectionTitle>Job opportunities by category</SectionTitle>
          {Object.keys(dash.data?.jobs_by_category ?? {}).length === 0 && <EmptyState title="No job opportunities yet" />}
          {Object.entries(dash.data?.jobs_by_category ?? {}).map(([k, v]) => (
            <div className="mini-stat" key={k}>
              <span>{k}</span><span><b>{v}</b></span>
            </div>
          ))}
        </Card>
      </div>
    </>
  );
}

function OpportunityRow({o}: {o: OpportunityItem}) {
  const info = deadlineInfo(o.deadline);
  const displayStatus = o.deadline_status || info.kind;
  return (
    <div className="mini-stat" style={{alignItems: 'flex-start', gap: 8}}>
      <div>
        <div>
          <Chip tone={TYPE_COLORS[o.type] || ''}>{o.type}</Chip>{' '}
          <b>{o.title}</b>
        </div>
        <div className="small muted">
          {o.organization_name || ''}{o.organization_name && o.country ? ' · ' : ''}{o.country || ''}
          {' · deadline '}{formatDateTime(o.deadline)}
        </div>
        <div className="row-flex" style={{marginTop: 4}}>
          <Chip tone={KIND_TONE[displayStatus] || ''}>{displayStatus}{info.kind !== 'UNKNOWN' && info.label !== displayStatus ? ` — ${info.label}` : ''}</Chip>
          {typeof o.eligibility_score === 'number' && <Chip>eligibility {o.eligibility_score}</Chip>}
          {typeof o.fit_score === 'number' && <Chip tone="b">fit {o.fit_score}</Chip>}
          {(o.signals || []).map((s) => <Chip key={s}>{s}</Chip>)}
          {o.url && o.url !== 'example.com' && (
            <a className="link small" href={o.url} target="_blank" rel="noopener noreferrer">submission / source ↗</a>
          )}
        </div>
      </div>
      <Chip tone={o.relevance_score >= 60 ? 'g' : 'o'}>{o.relevance_score}</Chip>
    </div>
  );
}
