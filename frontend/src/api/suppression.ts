import {request, RequestOptions} from './client';
import {SuppressionEntry} from '../types';

export function listSuppression(init?: RequestOptions): Promise<SuppressionEntry[]> {
  return request<SuppressionEntry[]>('/api/suppression-list', init);
}
