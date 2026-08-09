import {requestPaged, RequestOptions} from './client';
import {ContactRow, Paged} from '../types';

export interface ContactListParams {
  page?: number;
  pageSize?: number;
  q?: string;
}

export function listContacts(params: ContactListParams = {}, init?: RequestOptions): Promise<Paged<ContactRow>> {
  return requestPaged<ContactRow>('/api/contacts', {
    page: params.page,
    page_size: params.pageSize,
    q: params.q,
  }, init);
}
