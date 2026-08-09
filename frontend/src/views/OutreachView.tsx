import {useState} from 'react';
import {Link} from 'react-router-dom';
import {useQuery} from '@tanstack/react-query';
import {listMessages} from '../api';
import {MessageItem} from '../types';
import {formatDateTime} from '../utils/format';
import {DataTable, Column, Pagination} from '../components/DataTable';
import {Chip} from '../components/ui';
import {Tabs} from '../components/controls';
import {PageIntro} from '../components/panels';

const STATUS_TONE: Record<string, 'g' | 'o' | 'r' | 'b' | ''> = {
  SENT: 'g', DELIVERED: 'g', OPENED: 'b', CLICKED: 'b', REPLIED: 'g',
  QUEUED: 'o', DRAFT: '', VALIDATED: 'b', FAILED: 'r', EXCEPTION: 'r', BOUNCED: 'r',
};

const TABS = [
  {key: 'all', label: 'All'},
  {key: 'queued', label: 'Queued'},
  {key: 'sent', label: 'Sent'},
  {key: 'replied', label: 'Replied'},
  {key: 'failed', label: 'Failed'},
];

export default function OutreachView() {
  const [tab, setTab] = useState('all');
  const [page, setPage] = useState(1);
  const pageSize = 50;

  const query = useQuery({
    queryKey: ['messages', {page, tab}],
    queryFn: ({signal}) => listMessages({page, pageSize}, {signal}),
    placeholderData: (prev) => prev,
  });

  const all = query.data?.items ?? [];
  const rows = all.filter((m) => {
    if (tab === 'all') return true;
    if (tab === 'queued') return ['DRAFT', 'VALIDATED', 'QUEUED'].includes(m.status);
    if (tab === 'sent') return ['SENT', 'DELIVERED', 'OPENED', 'CLICKED'].includes(m.status);
    if (tab === 'replied') return m.status === 'REPLIED';
    if (tab === 'failed') return ['FAILED', 'EXCEPTION', 'BOUNCED'].includes(m.status);
    return true;
  });

  const counts = {
    all: all.length,
    queued: all.filter((m) => ['DRAFT', 'VALIDATED', 'QUEUED'].includes(m.status)).length,
    sent: all.filter((m) => ['SENT', 'DELIVERED', 'OPENED', 'CLICKED'].includes(m.status)).length,
    replied: all.filter((m) => m.status === 'REPLIED').length,
    failed: all.filter((m) => ['FAILED', 'EXCEPTION', 'BOUNCED'].includes(m.status)).length,
  };

  const columns: Column<MessageItem>[] = [
    {key: 'subject', label: 'Message', render: (m) => (
      <>
        <b>{m.subject || '(no subject)'}</b>
        <div className="small muted">{m.direction === 'inbound' ? 'Inbound' : 'Outbound'}{m.contact_name ? ` · to ${m.contact_name}` : ''}</div>
      </>
    )},
    {key: 'lead', label: 'Lead', render: (m) => m.lead_id
      ? <Link className="link small" to={`/leads/${m.lead_id}`}>{m.lead_title || `Lead #${m.lead_id}`}</Link>
      : <span className="small muted">—</span>},
    {key: 'status', label: 'Status', render: (m) => <Chip tone={STATUS_TONE[m.status] || ''}>{m.status}</Chip>},
    {key: 'sent', label: 'Sent', render: (m) => <span className="small muted">{formatDateTime(m.sent_at || m.created_at)}</span>},
  ];

  return (
    <>
      <PageIntro title="Outreach center" sub="Messages the agent validated and sent, with delivery status from webhook events." />
      <Tabs tabs={TABS.map((t) => ({key: t.key, label: t.label, count: counts[t.key as keyof typeof counts]}))} active={tab} onChange={setTab} />
      <div className="card" style={{marginTop: 12}}>
        <DataTable
          columns={columns}
          rows={rows}
          rowKey={(m) => m.id}
          loading={query.isLoading}
          error={query.isError ? (query.error as Error).message : null}
          onRetry={() => query.refetch()}
          emptyTitle="No messages in this group"
          emptyHint="Outreach is created by the agent during the daily cycle."
        />
        <Pagination page={page} pageSize={pageSize} total={query.data?.total ?? 0} onPageChange={setPage} />
      </div>
    </>
  );
}
