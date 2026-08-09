// ---------------------------------------------------------------------------
// Core API client: fetch wrapper with normalized errors, auth handling and
// request cancellation (spec §64/§65/§12).
//
// Auth rules (spec Fix 2):
//   - /api/auth/login failures surface as a normal ApiError (no reload, no
//     session clearing) so the login form can show "Invalid username or
//     password" and let the user retry.
//   - An expired/revoked session on any other endpoint clears the token and
//     notifies the AuthProvider (which shows a session-expired gate) —
//     never a full page reload.
// ---------------------------------------------------------------------------

import {Paged} from '../types';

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

// ---- Normalized error model (spec §65) ---------------------------------------
export type ApiErrorCode =
  | 'auth' | 'validation' | 'rate_limit' | 'server' | 'network'
  | 'not_found' | 'unknown';

export class ApiError extends Error {
  status: number;
  code: ApiErrorCode;
  details: string;
  retryable: boolean;

  constructor(status: number, message: string, code?: ApiErrorCode, details = '', retryable?: boolean) {
    super(message);
    this.name = 'ApiError';
    this.status = status;
    this.code = code ?? classifyStatus(status);
    this.details = details;
    this.retryable = retryable ?? [429, 500, 502, 503, 504].includes(status);
  }
}

function classifyStatus(status: number): ApiErrorCode {
  if (status === 401 || status === 403) return 'auth';
  if (status === 404) return 'not_found';
  if (status === 429) return 'rate_limit';
  if (status >= 400 && status < 500) return 'validation';
  if (status >= 500) return 'server';
  return 'unknown';
}

// ---- Session-expiry notification (no reload) ---------------------------------
type SessionExpiryHandler = () => void;
let _sessionExpiry: SessionExpiryHandler | null = null;

export function onSessionExpiry(fn: SessionExpiryHandler | null): void {
  _sessionExpiry = fn;
}

export interface RequestOptions extends RequestInit {
  /** 'required' (default) clears the session on 401/403; 'none' (login) does not. */
  auth?: 'required' | 'none';
}

function authHeaders(): Record<string, string> {
  const headers: Record<string, string> = {Accept: 'application/json'};
  const token = getToken();
  if (token) headers.Authorization = `Bearer ${token}`;
  return headers;
}

async function rawRequest(path: string, init: RequestOptions = {}): Promise<Response> {
  const {auth = 'required', ...rest} = init;
  const headers: Record<string, string> = {...authHeaders()};
  if (rest.body) headers['Content-Type'] = 'application/json';

  let res: Response;
  try {
    res = await fetch(`${API_BASE}${path}`, {...rest, headers});
  } catch {
    throw new ApiError(0, 'Network error — cannot reach the API. Check your connection and try again.', 'network', '', true);
  }

  if (res.status === 401 || res.status === 403) {
    // Surface the server's detail (e.g. "Invalid username or password") when
    // present, so the login form can show it verbatim (spec Fix 2).
    const text = await res.text().catch(() => '');
    let detail = '';
    try {
      const j = JSON.parse(text);
      if (typeof j.detail === 'string') detail = j.detail;
    } catch {
      /* plain-text body */
    }
    const message = detail || 'Invalid or expired session. Please sign in again.';
    if (auth === 'required' && getToken()) {
      // Expired/revoked session: clear the token and tell the app to show the
      // session-expired gate. Do NOT reload the page (spec Fix 2).
      clearToken();
      _sessionExpiry?.();
    }
    throw new ApiError(res.status, message);
  }

  if (!res.ok) {
    const text = await res.text().catch(() => '');
    let detail = text;
    try {
      const j = JSON.parse(text);
      if (typeof j.detail === 'string') detail = j.detail;
    } catch {
      /* plain-text body */
    }
    throw new ApiError(res.status, detail || res.statusText);
  }
  return res;
}

export async function request<T>(path: string, init: RequestOptions = {}): Promise<T> {
  const res = await rawRequest(path, init);
  if (res.status === 204) return undefined as T;
  return (await res.json()) as T;
}

/** List endpoints: parse the body + X-Total-Count header (spec §66). */
export async function requestPaged<T>(
  path: string,
  params: Record<string, string | number | boolean | undefined | null>,
  init: RequestOptions = {},
): Promise<Paged<T>> {
  const qs = new URLSearchParams();
  for (const [k, v] of Object.entries(params)) {
    if (v !== undefined && v !== null && v !== '') qs.set(k, String(v));
  }
  const q = qs.toString();
  const res = await rawRequest(`${path}${q ? `?${q}` : ''}`, init);
  const total = Number(res.headers.get('X-Total-Count') || 0);
  const items = (await res.json()) as T[];
  return {items, total};
}

