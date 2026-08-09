import {requestPaged, RequestOptions} from './client';
import {MessageItem, Paged} from '../types';

export interface MessageListParams {
  page?: number;
  pageSize?: number;
  q?: string;
}

export function listMessages(params: MessageListParams = {}, init?: RequestOptions): Promise<Paged<MessageItem>> {
  return requestPaged<MessageItem>('/api/messages', {
    page: params.page,
    page_size: params.pageSize,
    q: params.q,
  }, init);
}
