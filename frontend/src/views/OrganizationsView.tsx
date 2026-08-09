import {useState} from 'react';
import {useNavigate, useSearchParams} from 'react-router-dom';
import {useQuery} from '@tanstack/react-query';
import {listOrganizations} from '../api';
import {Organization} from '../types';
import {formatDate} from '../utils/format';
import {DataTable, Column, Pagination} from '../components/DataTable';
import {SearchInput} from '../components/controls';
import {Chip} from '../components/ui';
import {PageIntro} from '../components/panels';

export default function OrganizationsView() {
  const navigate = useNavigate();
  const [params, setParams] = useSearchParams();
  const q = params.get('q') || '';
  const [page, setPage] = useState(1);
  const pageSize = 50;

  const query = useQuery({
    queryKey: ['organizations', {page, q}],
    queryFn: ({signal}) => listOrganizations({page, pageSize, q}, {signal}),
    placeholderData: (prev) => prev,
  });

  const setQ = (v: string) => {
    const next = new URLSearchParams(params);
    if (v) next.set('q', v);
    else next.delete('q');
    setParams(next, {replace: true});
    setPage(1);
  };

  const columns: Column<Organization>[] = [
    {key: 'name', label: 'Organization', render: (o) => (
      <>
        <b>{o.name}</b>
        {o.domain && <div className="small muted">{o.domain}</div>}
      </>
    )},
    {key: 'country', label: 'Country', render: (o) => o.country || '—'},
    {key: 'type', label: 'Type', render: (o) => o.org_type || '—'},
    {key: 'contacts', label: 'Contacts', render: (o) => (
      <span>
        {(o.contacts || []).slice(0, 3).map((c) => (
          <Chip key={c.id} tone={c.email_verified ? 'g' : ''}>{c.full_name || c.email || c.role || 'contact'}</Chip>
        ))}
        {(o.contacts || []).length > 3 && <span className="small muted">+{o.contacts.length - 3}</span>}
      </span>
    )},
    {key: 'found', label: 'Found', render: (o) => <span className="small muted">{formatDate(o.created_at)}</span>},
  ];

  return (
    <>
      <PageIntro title="Organizations" sub={`${query.data?.total ?? 0} organizations in the CRM.`} />
      <div className="row-flex" style={{marginTop: 12}}>
        <SearchInput value={q} onChange={setQ} placeholder="Search organizations…" />
      </div>
      <div className="card" style={{marginTop: 12}}>
        <DataTable
          columns={columns}
          rows={query.data?.items ?? []}
          rowKey={(o) => o.id}
          onRowClick={(o) => navigate(`/organizations/${o.id}`)}
          loading={query.isLoading}
          error={query.isError ? (query.error as Error).message : null}
          onRetry={() => query.refetch()}
          emptyTitle="No organizations found"
          emptyHint="Organizations are added when the agent discovers new entities."
        />
        <Pagination page={page} pageSize={pageSize} total={query.data?.total ?? 0} onPageChange={setPage} />
      </div>
    </>
  );
}
