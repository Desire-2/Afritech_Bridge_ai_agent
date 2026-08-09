import {useParams} from 'react-router-dom';
import {useQuery} from '@tanstack/react-query';
import {getRun} from '../api';
import {formatDateTime} from '../utils/format';
import {Card, Chip, EmptyState, ErrorState, LoadingBlock, SectionTitle} from '../components/ui';
import {Breadcrumbs, Timeline, TimelineItem} from '../components/panels';

export default function RunDetailView() {
  const {id} = useParams<{id: string}>();
  const runId = Number(id);
  const query = useQuery({
    queryKey: ['run', runId],
    queryFn: ({signal}) => getRun(runId, {signal}),
    enabled: Number.isFinite(runId),
    refetchInterval: (q) => (q.state.data?.status === 'RUNNING' ? 10000 : false),
  });

  if (query.isLoading) return <LoadingBlock label="Loading run…" />;
  if (query.isError || !query.data) {
    return <Card><ErrorState message={(query.error as Error)?.message || 'Run not found'} /></Card>;
  }
  const run = query.data;

  const timeline: TimelineItem[] = [
    {title: 'Run started', detail: `${run.agent_name.replace(/_/g, ' ')} · trigger ${run.trigger}`, at: run.started_at},
    ...(run.outputs || []).map((o) => ({
      title: `${o.action === 'created' ? 'Created' : 'Updated'} ${o.entity_type.toLowerCase()}`,
      detail: o.action === 'created' ? `New ${o.entity_type} record #${o.entity_id}` : `${o.entity_type} #${o.entity_id}`,
    })),
    {title: 'Run finished', detail: `${run.status}${run.duration_seconds != null ? ` · ${run.duration_seconds.toFixed(1)}s` : ''}`, at: run.finished_at, tone: run.status === 'FAILED' ? 'err' : run.status === 'RETRY_SCHEDULED' ? 'warn' : 'ok'},
  ];

  return (
    <>
      <Breadcrumbs items={[{label: 'Overview', to: '/overview'}, {label: 'Runs', to: '/runs'}, {label: `Run #${run.id}`}]} />
      <div className="grid g-2" style={{marginTop: 12}}>
        <Card>
          <h2 style={{margin: 0}}>Run #{run.id} — {run.agent_name.replace(/_/g, ' ')}</h2>
          <div className="row-flex" style={{marginTop: 8}}>
            <Chip tone={run.status === 'FAILED' ? 'r' : run.status === 'RETRY_SCHEDULED' ? 'o' : run.status === 'RUNNING' ? 'b' : 'g'}>
              {run.status === 'RUNNING' ? '⏳ ' : ''}{run.status}
            </Chip>
            {run.stage && <Chip>{run.stage}</Chip>}
            <Chip>{run.trigger}</Chip>
          </div>
          <div className="kv" style={{marginTop: 12}}>
            <dt>Started</dt><dd>{formatDateTime(run.started_at)}</dd>
            <dt>Finished</dt><dd>{formatDateTime(run.finished_at)}</dd>
            <dt>Duration</dt><dd>{run.duration_seconds != null ? run.duration_seconds.toFixed(1) + 's' : '—'}</dd>
            <dt>Items processed</dt><dd>{run.items_processed}</dd>
            <dt>Job</dt><dd>{run.job_id || '—'}</dd>
            <dt>Parent run</dt><dd>{run.parent_run_id || '—'}</dd>
            <dt>Retry count</dt><dd>{run.retry_count ?? 0}</dd>
            {run.error && <span style={{display: 'contents'}}><dt>Error</dt><dd className="small error">{run.error.slice(0, 500)}</dd></span>}
          </div>
        </Card>

        <Card>
          <SectionTitle>Timeline</SectionTitle>
          <Timeline items={timeline} />
        </Card>
      </div>

      <div className="grid g-2" style={{marginTop: 14}}>
        <Card>
          <SectionTitle>Entities produced ({run.outputs?.length ?? 0})</SectionTitle>
          {(run.outputs ?? []).length === 0 && <EmptyState title="No entity outputs recorded" hint="Some steps don't create records (e.g. analytics)." />}
          <div className="table-wrap">
            <table>
              <thead><tr><th>Action</th><th>Entity type</th><th>Id</th></tr></thead>
              <tbody>
                {(run.outputs ?? []).map((o) => (
                  <tr key={o.id}>
                    <td><Chip tone={o.action === 'created' ? 'g' : 'o'}>{o.action}</Chip></td>
                    <td>{o.entity_type}</td>
                    <td>{o.entity_id}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        </Card>
        <Card>
          <SectionTitle>Metrics</SectionTitle>
          {run.metrics && Object.keys(run.metrics).length > 0 ? (
            <pre className="log">{JSON.stringify(run.metrics, null, 2).slice(0, 4000)}</pre>
          ) : (
            <EmptyState title="No metrics recorded" />
          )}
        </Card>
      </div>
    </>
  );
}
