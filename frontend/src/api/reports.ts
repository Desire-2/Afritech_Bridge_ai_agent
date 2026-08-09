import {request, RequestOptions} from './client';
import {DailyReport, Overview} from '../types';

export function getOverview(init?: RequestOptions): Promise<Overview> {
  return request<Overview>('/api/dashboard/overview', init);
}

export function getDailyReport(init?: RequestOptions): Promise<DailyReport> {
  return request<DailyReport>('/api/dashboard/report', init);
}
