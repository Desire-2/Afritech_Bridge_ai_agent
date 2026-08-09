import {useMemo, useState} from 'react';
import {Link, useNavigate, useSearchParams} from 'react-router-dom';
import {useQuery} from '@tanstack/react-query';
import {listLeads} from '../api';
import {Lead} from '../types';
import {serviceLabel, stageClass} from '../utils/config';
import {formatCurrency} from '../utils/format';
import {DataTable, Column, Pagination} from '../components/DataTable';
import {FilterBar, SearchInput, Tabs} from '../components/controls';
import {PageIntro} from '../components/panels';

const STAGE_FILTERS = [
  {key: 'QUALIFIED', label: 'Qualified'},
  {key: 'RESEARCHING', label: 'Researching'},
  {key: 'CONTACTED', label: 'Contacted'},
  {key: 'ENGAGED', label: 'Engaged'},
  {key: 'MEETING', label: 'Meeting'},
  {key: 'PROPOSAL', label: 'Proposal'},
];

const PRIORITY_FILTERS = [
  {value: 'EXTREMELY_HIGH', label: 'P0 · Immediate'},
  {value: 'HIGH', label: 'P1 · High value'},
  {value: 'MEDIUM', label: 'P2 · Strong prospect'},
  {value: 'LOW', label: 'P3 · Nurture'},
];

export default function LeadsView() {
  const navigate = useNavigate();
  const [params, setParams] = useSearchParams();
  const [page, setPage] = useState(1);
  const [pageSize, setPageSize] = useState(50);
  const [tab, setTab] = useState('all');
  const q = params.get('q') || '';
  const priority = params.get('priority') || '';
  const service = params.get('service') || '';
  const stage = params.get('stage') || '';
  const country = params.get('country') || '';

  const setParam = (key: string, value: string) => {
    const next = new URLSearchParams(params);
    if (value) next.set(key, value);
    else next.delete(key);
    setParams(next, {replace: true});
    setPage(1);
  };

  // Filters live in the URL so refreshing preserves them (spec §67).
  const effectiveStage = tab === 'all' ? stage : tab;

  const query = useQuery({
    queryKey: ['leads', {page, pageSize, q, priority, service, stage: effectiveStage, country}],
    queryFn: ({signal}) => listLeads({page, pageSize, q, priority, service, stage: effectiveStage, country}, {signal}),
    placeholderData: (prev) => prev,
  });

  const countries = useMemo(() => {
    const set = new Set<string>();
    for (const l of query.data?.items ?? []) set.add(l.country || '');
    return [...set].filter(Boolean).sort();
  }, [query.data]);

  const columns: Column<Lead>[] = [
    {key: 'score', label: 'Score', render: (l) => (
      <Link className="link" to={`/leads/${l.id}`} style={{fontWeight: 700, color: 'var(--accent)'}}>{l.lead_score}</Link>
    )},
    {key: 'lead', label: 'Lead', render: (l) => (
      <>
        <Link className="link" to={`/leads/${l.id}`} style={{fontWeight: 600}}>{l.title}</Link>
        {l.opportunity_summary && <div className="small muted">{l.opportunity_summary.slice(0, 90)}</div>}
      </>
    )},
    {key: 'service', label: 'Service', render: (l) => <span className="small">{serviceLabel(l.service_offer)}</span>},
    {key: 'stage', label: 'Stage', render: (l) => <span className={stageClass(l.stage)}>{l.stage}</span>},
    {key: 'priority', label: 'Priority', render: (l) => <span className="small">{l.priority || '—'}</span>},
    {key: 'value', label: 'Est. value', render: (l) => <span className="small">{formatCurrency(l.estimated_value, l.estimated_value_currency)}</span>},
  ];

  return (
    <>
      <PageIntro title="Leads — work queue" sub="Server-side pagination and filters. Refresh preserves your filters." />
      <Tabs
        tabs={[
          {key: 'all', label: 'All'},
          ...STAGE_FILTERS.map((s) => ({key: s.key, label: s.label})),
        ]}
        active={tab}
        onChange={(k) => { setTab(k); setPage(1); }}
      />
      <div className="row-flex" style={{marginTop: 12, justifyContent: 'space-between'}}>
        <SearchInput value={q} onChange={(v) => setParam('q', v)} placeholder="Search leads…" />
      </div>
      <FilterBar
        filters={[
          {key: 'priority', label: 'Priority', options: PRIORITY_FILTERS, allLabel: 'All priorities'},
          {key: 'service', label: 'Service', options: Object.entries(SERVICE_OPTIONS).map(([v, l]) => ({value: v, label: l}))},
          {key: 'country', label: 'Country', options: countries.map((c) => ({value: c, label: c}))},
        ]}
        values={{priority, service, country}}
        onChange={(k, v) => setParam(k, v)}
      />
      <div className="card" style={{marginTop: 12}}>
        <DataTable
          columns={columns}
          rows={query.data?.items ?? []}
          rowKey={(l) => l.id}
          onRowClick={(l) => navigate(`/leads/${l.id}`)}
          loading={query.isLoading}
          error={query.isError ? (query.error as Error).message : null}
          onRetry={() => query.refetch()}
          emptyTitle="No leads match these filters"
          emptyHint="The agent creates leads from researched evidence during the daily cycle."
        />
        <Pagination page={page} pageSize={pageSize} total={query.data?.total ?? 0} onPageChange={setPage} onPageSizeChange={setPageSize} />
      </div>
    </>
  );
}

const SERVICE_OPTIONS: Record<string, string> = {
  software: 'Software development',
  training: 'Tech education',
  job_placement: 'Job placement',
  rural_digital_skills: 'Rural digital skills',
  partnership: 'Partnerships',
  consulting: 'Consulting',
};
