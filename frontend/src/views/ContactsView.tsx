import {useState} from 'react';
import {Link, useSearchParams} from 'react-router-dom';
import {useQuery} from '@tanstack/react-query';
import {listContacts} from '../api';
import {ContactRow} from '../types';
import {VERIFICATION_LABELS} from '../utils/config';
import {DataTable, Column, Pagination} from '../components/DataTable';
import {SearchInput} from '../components/controls';
import {Chip, ConfidenceBadge} from '../components/ui';
import {PageIntro} from '../components/panels';

function verificationTone(state: string | null): 'g' | 'o' | 'r' | 'b' | '' {
  switch (state) {
    case 'VERIFIED': return 'g';
    case 'DOMAIN_VALID':
    case 'MAIL_SERVER_VALID':
    case 'FORMAT_VALID': return 'b';
    case 'INVALID':
    case 'RISKY':
    case 'BOUNCED': return 'r';
    default: return '';
  }
}

export default function ContactsView() {
  const [params, setParams] = useSearchParams();
  const q = params.get('q') || '';
  const [page, setPage] = useState(1);
  const pageSize = 50;

  const query = useQuery({
    queryKey: ['contacts', {page, q}],
    queryFn: ({signal}) => listContacts({page, pageSize, q}, {signal}),
    placeholderData: (prev) => prev,
  });

  const setQ = (v: string) => {
    const next = new URLSearchParams(params);
    if (v) next.set('q', v);
    else next.delete('q');
    setParams(next, {replace: true});
    setPage(1);
  };

  const columns: Column<ContactRow>[] = [
    {key: 'name', label: 'Person', render: (c) => (
      <>
        <b>{c.full_name || '—'}</b>
        {c.email && <div className="small muted">{c.email}</div>}
      </>
    )},
    {key: 'role', label: 'Role', render: (c) => <span className="small">{c.role || c.role_type || '—'}</span>},
    {key: 'org', label: 'Organization', render: (c) => (
      <Link className="link" to={`/organizations/${c.organization.id}`}>{c.organization.name}</Link>
    )},
    {key: 'verification', label: 'Verification', render: (c) => (
      <span className="row-flex" style={{gap: 6}}>
        <Chip tone={verificationTone(c.verification_state)}>{VERIFICATION_LABELS[c.verification_state || 'UNKNOWN'] || c.verification_state || 'UNKNOWN'}</Chip>
        <ConfidenceBadge value={c.verification_confidence} />
        {c.is_primary && <Chip tone="g">primary</Chip>}
        {c.is_opted_out && <Chip tone="r">opted out</Chip>}
      </span>
    )},
  ];

  return (
    <>
      <PageIntro
        title="Contact intelligence"
        sub="People identified by the agent, with their verification state. Verification levels come from the backend pipeline — nothing is shown as verified unless the backend verified it."
      />
      <div className="row-flex" style={{marginTop: 12}}>
        <SearchInput value={q} onChange={setQ} placeholder="Search people, emails, roles…" />
      </div>
      <div className="card" style={{marginTop: 12}}>
        <DataTable
          columns={columns}
          rows={query.data?.items ?? []}
          rowKey={(c) => c.id}
          loading={query.isLoading}
          error={query.isError ? (query.error as Error).message : null}
          onRetry={() => query.refetch()}
          emptyTitle="No contacts found"
          emptyHint="Contacts are extracted from research evidence during the daily cycle."
        />
        <Pagination page={page} pageSize={pageSize} total={query.data?.total ?? 0} onPageChange={setPage} />
      </div>
    </>
  );
}
