import {request, RequestOptions} from './client';
import {ActivityResponseBundle} from '../types';

export function getActivity(limit = 20, init?: RequestOptions): Promise<ActivityResponseBundle> {
  return request<ActivityResponseBundle>(`/api/activity?limit=${limit}`, init);
}
