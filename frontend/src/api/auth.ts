import {request, RequestOptions} from './client';

export interface LoginResult {
  token: string;
  username: string;
  expires_in_hours: number;
}

/** Authenticated with auth:'none' so a failed login surfaces as an ApiError
 * (401 "Invalid username or password") instead of clearing the session or
 * reloading the page (spec Fix 2). */
export function login(username: string, password: string): Promise<LoginResult> {
  return request<LoginResult>('/api/auth/login', {
    method: 'POST',
    auth: 'none',
    body: JSON.stringify({username, password}),
  });
}
