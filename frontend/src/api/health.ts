import {request, RequestOptions} from './client';
import {Health} from '../types';

export function getHealth(init?: RequestOptions): Promise<Health> {
  return request<Health>('/health', {auth: 'none', ...init});
}
