import {request, RequestOptions} from './client';
import {OpportunityDashboard, OpportunitiesResponse} from '../types';

export function getOpportunityDashboard(init?: RequestOptions): Promise<OpportunityDashboard> {
  return request<OpportunityDashboard>('/api/dashboard/opportunities', init);
}

export function listOpportunities(init?: RequestOptions): Promise<OpportunitiesResponse> {
  return request<OpportunitiesResponse>('/api/opportunities', init);
}

export function listJobOpportunities(init?: RequestOptions): Promise<import('../types').JobItem[]> {
  return request<import('../types').JobItem[]>('/api/job-opportunities', init);
}
