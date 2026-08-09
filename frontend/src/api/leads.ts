import {request, requestPaged, RequestOptions} from './client';
import {Lead, LeadDetail, Paged} from '../types';

export interface LeadListParams {
  page?: number;
  pageSize?: number;
  q?: string;
  priority?: string;
  service?: string;
  stage?: string;
  country?: string;
}

export function listLeads(params: LeadListParams = {}, init?: RequestOptions): Promise<Paged<Lead>> {
  return requestPaged<Lead>('/api/leads', {
    page: params.page,
    page_size: params.pageSize,
    q: params.q,
    priority: params.priority,
    service: params.service,
    stage: params.stage,
    country: params.country,
  }, init);
}

export function getLead(id: number, init?: RequestOptions): Promise<LeadDetail> {
  return request<LeadDetail>(`/api/leads/${id}`, init);
}
