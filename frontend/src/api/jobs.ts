import {request, RequestOptions} from './client';
import {JobRow, JobStatus, RunResult} from '../types';

export type JobKind = 'daily' | 'discovery' | 'retry_failed' | 'retry_due';

export function listJobs(limit = 50, init?: RequestOptions): Promise<JobRow[]> {
  return request<JobRow[]>(`/api/jobs?limit=${limit}`, init);
}

export function getJobStatus(id: number, init?: RequestOptions): Promise<JobStatus> {
  return request<JobStatus>(`/api/jobs/${id}`, init);
}

export function trigger(kind: JobKind, init?: RequestOptions): Promise<RunResult> {
  const path =
    kind === 'daily' ? '/api/run/daily'
    : kind === 'discovery' ? '/api/run/discovery'
    : kind === 'retry_failed' ? '/api/run/retry-failed'
    : '/api/run/retry-due';
  return request<RunResult>(path, {method: 'POST', body: '{}', ...init});
}

// NOTE: the previous runJobAndWait() polling helper was removed — the Agent
// control center enqueues with trigger() and the work-queue view auto-refreshes
// via TanStack Query, which is simpler and survives navigation (spec §12).
