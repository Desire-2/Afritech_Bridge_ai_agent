import {request, RequestOptions} from './client';
import {AgentRun, AgentRunDetail} from '../types';

export function listRuns(limit = 50, init?: RequestOptions): Promise<AgentRun[]> {
  return request<AgentRun[]>(`/api/agent-runs?limit=${limit}`, init);
}

export function getRun(id: number, init?: RequestOptions): Promise<AgentRunDetail> {
  return request<AgentRunDetail>(`/api/agent-runs/${id}`, init);
}
