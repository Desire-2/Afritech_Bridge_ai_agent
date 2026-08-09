import {useEffect, useRef, useState} from 'react';
import {Link} from 'react-router-dom';
import {useQuery} from '@tanstack/react-query';
import {listJobs, listRuns, trigger, JobKind} from '../api';
import {formatRelative} from '../utils/format';
import {Card, Chip, EmptyState, LoadingBlock, SectionTitle} from '../components/ui';
import {AgentActivity, PageIntro, SystemStatus} from '../components/panels';

const JOB_LABELS: Record<string, string> = {
  daily_cycle: 'Daily cycle',
  discovery: 'Discovery',
  research: 'Research',
  outreach: 'Outreach',
  retry_failed: 'Retry failed steps',
  retry_due: 'Retry rate-limited steps',
};

export default function AgentView() {
  const jobs = useQuery({queryKey: ['jobs'], queryFn: ({signal}) => listJobs(30, {signal}), refetchInterval: 15000});
  const runs = useQuery({queryKey: ['runs'], queryFn: ({signal}) => listRuns(10, {signal}), refetchInterval: 15000});
  const [busy, setBusy] = useState<JobKind | null>(null);
  const [message, setMessage] = useState('');
  const abortRef = useRef<AbortController | null>(null);

  // Abort any in-flight enqueue when the view unmounts (spec §12).
  useEffect(() => () => abortRef.current?.abort(), []);

  const run = async (kind: JobKind) => {
    abortRef.current?.abort();
    const ctrl = new AbortController();
    abortRef.current = ctrl;
    setBusy(kind);
    setMessage(`Enqueued ${kind.replace(/_/g, ' ')} — working in the background…`);
    try {
      const res = await trigger(kind, {signal: ctrl.signal});
      setMessage(`Job #${res.job_id} queued. It runs in the background; this page refreshes automatically.`);
    } catch (e) {
      if ((e as Error).name === 'ApiError' && (e as {status?: number}).status === 0 && (e as Error).message.includes('cancelled')) {
        return;
      }
      setMessage('Failed to enqueue: ' + (e as Error).message);
    } finally {
      setBusy(null);
    }
  };

  const running = (jobs.data ?? []).filter((j) => j.status === 'RUNNING').length;
  const queued = (jobs.data ?? []).filter((j) => j.status === 'QUEUED').length;
  const failed = (runs.data ?? []).filter((r) => r.status === 'FAILED');

  return (
    <>
      <PageIntro title="Agent control center" sub="Live status, work queue and manual triggers. Every action enqueues a background job — the API never blocks." />
      <div className="grid g-cards" style={{marginTop: 14}}>
        <Card>
          <div className="big">{running}</div>
          <div className="label">Jobs running</div>
        </Card>
        <Card>
          <div className="big">{queued}</div>
          <div className="label">Jobs queued</div>
        </Card>
        <Card>
          <div className="big" style={{color: failed.length ? 'var(--bad)' : 'var(--good)'}}>{failed.length}</div>
          <div className="label">Recent failed runs</div>
        </Card>
      </div>

      <div className="grid g-2" style={{marginTop: 14}}>
        <Card>
          <SectionTitle>Agent status</SectionTitle>
          <AgentActivity />
          <SystemStatus />
        </Card>

        <Card>
          <SectionTitle>Manual triggers</SectionTitle>
          <p className="small muted" style={{marginBottom: 12}}>
            These enqueue real background jobs (spec §38). Watch the work queue below update.
          </p>
          <div className="row-flex">
            {(['daily', 'discovery', 'retry_failed', 'retry_due'] as JobKind[]).map((k) => (
              <button key={k} className="btn" disabled={busy !== null} onClick={() => run(k)}>
                {busy === k ? 'Enqueuing…' : k === 'daily' ? 'Run daily cycle' : k === 'discovery' ? 'Run discovery' : k === 'retry_failed' ? 'Retry failed' : 'Retry rate-limited'}
              </button>
            ))}
          </div>
          {message && <pre className="log" style={{marginTop: 12}}>{message}</pre>}
        </Card>
      </div>

      <div className="grid g-2" style={{marginTop: 14}}>
        <Card>
          <SectionTitle>Work queue (recent jobs)</SectionTitle>
          {jobs.isLoading && <LoadingBlock label="Loading jobs…" />}
          {(jobs.data ?? []).length === 0 && !jobs.isLoading && <EmptyState title="No jobs yet" hint="Trigger one above or wait for the scheduler." />}
          {(jobs.data ?? []).map((j) => (
            <div className="mini-stat" key={j.id}>
              <span>
                <b>{JOB_LABELS[j.job_type] || j.job_type}</b>
                <div className="small muted">#{j.id} · attempts {j.attempts}/{j.max_attempts}</div>
              </span>
              <span className="row-flex" style={{gap: 6}}>
                <Chip tone={j.status === 'RUNNING' ? 'b' : j.status === 'FAILED' ? 'r' : j.status === 'QUEUED' ? 'o' : 'g'}>
                  {j.status === 'RUNNING' ? '⏳ ' : ''}{j.status}
                </Chip>
                <span className="small muted">{formatRelative(j.created_at)}</span>
              </span>
            </div>
          ))}
        </Card>

        <Card>
          <SectionTitle>Recent runs</SectionTitle>
          {(runs.data ?? []).map((r) => (
            <div className="mini-stat" key={r.id}>
              <Link className="link" to={`/runs/${r.id}`} style={{fontWeight: 600}}>
                #{r.id} {r.agent_name.replace(/_/g, ' ')}
                <div className="small muted">{r.status}{r.error ? ' — ' + r.error.slice(0, 60) : ''}</div>
              </Link>
              <span className="small muted">{formatRelative(r.started_at)}</span>
            </div>
          ))}
          {(runs.data ?? []).length === 0 && <EmptyState title="No runs yet" />}
        </Card>
      </div>
    </>
  );
}
