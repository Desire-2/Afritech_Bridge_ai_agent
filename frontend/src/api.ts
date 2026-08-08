// ---------------------------------------------------------------------------
// API client with Bearer-token auth (session token from login, or legacy
// ADMIN_TOKEN), used by all views. Token is stored in localStorage; on 401/403
// the app shows the login gate.
//
// The API origin is configurable via VITE_API_BASE_URL (.env file, see
// .env.example):
//   - empty (default): relative requests — in dev the Vite proxy forwards them
//     to the backend, and in production FastAPI serves this app at /app on the
//     same origin
//   - set (e.g. https://agent.example.com): requests go to that origin directly
// ---------------------------------------------------------------------------

import {
  AgentRun,
  Conversation,
  Health,
  Lead,
  LeadDetail,
  OpportunityDashboard,
  OpportunitiesResponse,
  Organization,
  Overview,
  RunResult,
  SuppressionEntry,
} from './types';

// VITE_ vars are inlined at build time; trailing slashes are stripped so
// `${API_BASE}${path}` never produces a double slash.
const API_BASE: string = (import.meta.env.VITE_API_BASE_URL || '').replace(/\/+$/, '');

const TOKEN_KEY = 'agent_token';

export function getToken(): string {
  return localStorage.getItem(TOKEN_KEY) || '';
}

export function setToken(token: string): void {
  localStorage.setItem(TOKEN_KEY, token.trim());
}

export function clearToken(): void {
  localStorage.removeItem(TOKEN_KEY);
}

export class ApiError extends Error {
  status: number;

  constructor(status: number, message: string) {
    super(message);
    this.status = status;
  }
}

async function request<T>(path: string, init?: RequestInit): Promise<T> {
  const token = getToken();
  const headers: Record<string, string> = {Accept: 'application/json'};
  if (token) headers.Authorization = `Bearer ${token}`;
  if (init?.body) headers['Content-Type'] = 'application/json';

  const res = await fetch(`${API_BASE}${path}`, {...init, headers});
  if (res.status === 401 || res.status === 403) {
    // Expired/invalid token — return to the gate instead of showing a dead-end error
    clearToken();
    window.location.reload();
    throw new ApiError(res.status, 'auth');
  }
  if (!res.ok) {
    const text = await res.text().catch(() => '');
    throw new ApiError(res.status, text || res.statusText);
  }
  return (await res.json()) as T;
}

export interface LoginResult {
  token: string;
  username: string;
  expires_in_hours: number;
}

export const api = {
  health: () => request<Health>('/health'),

  login: (username: string, password: string) =>
    request<LoginResult>('/api/auth/login', {
      method: 'POST',
      body: JSON.stringify({username, password}),
    }),

  overview: () => request<Overview>('/api/dashboard/overview'),
  opportunities: () => request<OpportunityDashboard>('/api/dashboard/opportunities'),
  opportunityList: () => request<OpportunitiesResponse>('/api/opportunities'),

  leads: (limit = 200) => request<Lead[]>(`/api/leads?limit=${limit}`),
  leadDetail: (id: number) => request<LeadDetail>(`/api/leads/${id}`),

  organizations: (limit = 200) => request<Organization[]>(`/api/organizations?limit=${limit}`),
  conversations: (limit = 100) => request<Conversation[]>(`/api/conversations?limit=${limit}`),
  agentRuns: (limit = 50) => request<AgentRun[]>(`/api/agent-runs?limit=${limit}`),
  suppression: () => request<SuppressionEntry[]>('/api/suppression-list'),

  runDaily: () => request<RunResult>('/api/run/daily', {method: 'POST', body: '{}'}),
  runDiscovery: () => request<RunResult>('/api/run/discovery', {method: 'POST', body: '{}'}),
};

export const STAGES = [
  'DISCOVERED', 'RESEARCHING', 'QUALIFIED', 'CONTACTED',
  'ENGAGED', 'MEETING', 'PROPOSAL', 'WON', 'LOST',
];

export function formatValue(value: number | null | undefined, currency?: string | null): string {
  if (value === null || value === undefined || Number.isNaN(value)) return '—';
  return Number(value).toLocaleString() + ' ' + (currency || 'RWF');
}

export function formatDate(iso: string | null | undefined): string {
  if (!iso) return '—';
  return new Date(iso).toLocaleString();
}

export function stageClass(stage: string): string {
  return 'pill-st st-' + stage;
}
