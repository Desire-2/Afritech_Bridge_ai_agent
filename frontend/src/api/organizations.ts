import {request, requestPaged, RequestOptions} from './client';
import {Organization, OrganizationDetail, Paged} from '../types';

export interface OrgListParams {
  page?: number;
  pageSize?: number;
  q?: string;
  country?: string;
  orgType?: string;
}

export function listOrganizations(params: OrgListParams = {}, init?: RequestOptions): Promise<Paged<Organization>> {
  return requestPaged<Organization>('/api/organizations', {
    page: params.page,
    page_size: params.pageSize,
    q: params.q,
    country: params.country,
    org_type: params.orgType,
  }, init);
}

export function getOrganization(id: number, init?: RequestOptions): Promise<OrganizationDetail> {
  return request<OrganizationDetail>(`/api/organizations/${id}`, init);
}
