import {useState} from 'react';
import {Link, useSearchParams} from 'react-router-dom';
import {useQuery} from '@tanstack/react-query';
import {listConversations} from '../api';
import {Conversation} from '../types';
import {formatDateTime} from '../utils/format';
import {DataTable, Column, Pagination} from '../components/DataTable';
import {SearchInput} from '../components/controls';
import {Chip} from '../components/ui';
import {PageIntro} from '../components/panels';

export default function ConversationsView() {
  const [params, setParams] = useSearchParams();
  const q = params.get('q') || '';
  const [page, setPage] = useState(1);
  const pageSize = 50;

  const query = useQuery({
    queryKey: ['conversations', {page, q}],
    queryFn: ({signal}) => listConversations({page, pageSize, q}, {signal}),
    placeholderData: (prev) => prev,
  });

  const setQ = (v: string) => {
    const next = new URLSearchParams(params);
    if (v) next.set('q', v);
    else next.delete('q');
    setParams(next, {replace: true});
    setPage(1);
  };

  const columns: Column<Conversation>[] = [
    {key: 'subject', label: 'Subject', render: (c) => (
      <Link className="link" to={`/conversations/${c.id}`} style={{fontWeight: 600}}>{c.subject || '(no subject)'}</Link>
    )},
    {key: 'status', label: 'Status', render: (c) => <Chip tone={c.status === 'ACTIVE' ? 'g' : c.status === 'CLOSED' ? 'r' : ''}>{c.status}</Chip>},
    {key: 'channel', label: 'Channel', render: (c) => c.channel},
    {key: 'lead', label: 'Lead', render: (c) => c.lead_id ? <Link className="link small" to={`/leads/${c.lead_id}`}>#{c.lead_id}</Link> : <span className="small muted">—</span>},
    {key: 'open', label: '', render: (c) => <span className="link small">Open →</span>},
    {key: 'last', label: 'Last message', render: (c) => <span className="small muted">{formatDateTime(c.last_message_at)}</span>},
  ];

  return (
    <>
      <PageIntro title="Conversations" sub="Threads with organizations that replied to outreach — open one to see the AI interpretation and next action." />
      <div className="row-flex" style={{marginTop: 12}}>
        <SearchInput value={q} onChange={setQ} placeholder="Search conversations…" />
      </div>
      <div className="card" style={{marginTop: 12}}>
        <DataTable
          columns={columns}
          rows={query.data?.items ?? []}
          rowKey={(c) => c.id}
          loading={query.isLoading}
          error={query.isError ? (query.error as Error).message : null}
          onRetry={() => query.refetch()}
          emptyTitle="No conversations yet"
          emptyHint="Replies to outreach appear here."
        />
        <Pagination page={page} pageSize={pageSize} total={query.data?.total ?? 0} onPageChange={setPage} />
      </div>
    </>
  );
}
