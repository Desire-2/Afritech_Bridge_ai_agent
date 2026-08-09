import {request, requestPaged, RequestOptions} from './client';
import {Conversation, ConversationDetail, Paged} from '../types';

export interface ConversationListParams {
  page?: number;
  pageSize?: number;
  q?: string;
}

export function listConversations(params: ConversationListParams = {}, init?: RequestOptions): Promise<Paged<Conversation>> {
  return requestPaged<Conversation>('/api/conversations', {
    page: params.page,
    page_size: params.pageSize,
    q: params.q,
  }, init);
}

export function getConversation(id: number, init?: RequestOptions): Promise<ConversationDetail> {
  return request<ConversationDetail>(`/api/conversations/${id}`, init);
}
