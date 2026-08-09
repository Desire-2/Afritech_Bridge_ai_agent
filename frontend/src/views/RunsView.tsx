import {Link} from 'react-router-dom';
import {useQuery} from '@tanstack/react-query';
import {listRuns} from '../api';
import {AgentRun} from '../types';
import {formatRelative} from '../utils/format';
import {DataTable, Column} from '../components/DataTable';
import {Chip} from '../components/ui';
import {PageIntro} from '../components/panels';

function statusTone(status: string): 'g' | 'o' | 'r' | 'b' | '' {
  if (status === 'DONE' || status === 'SUCCESS') return 'g';
  if (status === 'FAILED') return 'r';
  if (status === 'RETRY_SCHEDULED' || status === 'RETRIED') return 'o';
  if (status === 'RUNNING') return 'b';
  return '';
}

export default function RunsView() {
  const runs = useQuery({
    queryKey: ['runs'],
    queryFn: ({signal}) => listRuns(50, {signal}),
    refetchInterval: 15000,
    placeholderData: (prev) => prev,
  });

  const columns: Column<AgentRun>[] = [
    {key: 'id', label: 'Run', render: (r) => <Link className="link" to={`/runs/${r.id}`} style={{fontWeight: 700}}>#{r.id}</Link>},
    {key: 'agent', label: 'Agent', render: (r) => r.agent_name.replace(/_/g, ' ')},
    {key: 'trigger', label: 'Trigger', render: (r) => <Chip>{r.trigger}</Chip>},
    {key: 'status', label: 'Status', render: (r) => (
      <>
        <Chip tone={statusTone(r.status)}>{r.status === 'RUNNING' ? '⏳ ' : ''}{r.status}</Chip>
        {r.stage && <Chip>{r.stage}</Chip>}
        {r.error && r.status !== 'RETRY_SCHEDULED' && (
          <div className="small error" title={r.error}>{r.error.slice(0, 100)}</div>
        )}
      </>
    )},
    {key: 'items', label: 'Items', render: (r) => r.items_processed},
    {key: 'duration', label: 'Dur.', render: (r) => <span className="small muted">{r.duration_seconds != null ? r.duration_seconds.toFixed(1) + 's' : '—'}</span>},
    {key: 'started', label: 'Started', render: (r) => <span className="small muted">{formatRelative(r.started_at)}</span>},
  ];

  return (
    <>
      <PageIntro title="Agent runs" sub="Every tracked run with its status, stage and what it produced. Auto-refreshes." />
      <div className="card" style={{marginTop: 12}}>
        <DataTable
          columns={columns}
          rows={runs.data ?? []}
          rowKey={(r) => r.id}
          loading={runs.isLoading}
          error={runs.isError ? (runs.error as Error).message : null}
          onRetry={() => runs.refetch()}
          emptyTitle="No agent runs yet"
          emptyHint="Runs are recorded whenever the agent executes a step."
        />
      </div>
    </>
  );
}
