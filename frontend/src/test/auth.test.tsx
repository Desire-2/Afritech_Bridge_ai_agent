import {beforeEach, describe, expect, it, vi} from 'vitest';
import {renderHook, act} from '@testing-library/react';
import {AuthProvider, useAuth} from '../auth/AuthContext';

function jsonResponse(body: unknown, status = 200): Response {
  return new Response(JSON.stringify(body), {status, headers: {'Content-Type': 'application/json'}});
}

describe('AuthContext', () => {
  beforeEach(() => {
    localStorage.clear();
    vi.restoreAllMocks();
  });

  it('stores the session token on successful login', async () => {
    vi.stubGlobal('fetch', vi.fn().mockResolvedValue(
      jsonResponse({token: 'session-1', username: 'admin', expires_in_hours: 12}),
    ));
    const {result} = renderHook(() => useAuth(), {wrapper: AuthProvider});
    await act(async () => {
      await result.current.login('admin', 'secret');
    });
    expect(result.current.token).toBe('session-1');
    expect(localStorage.getItem('agent_token')).toBe('session-1');
  });

  it('login failure surfaces the server message and does NOT set a token', async () => {
    vi.stubGlobal('fetch', vi.fn().mockResolvedValue(
      jsonResponse({detail: 'Invalid username or password'}, 401),
    ));
    const {result} = renderHook(() => useAuth(), {wrapper: AuthProvider});
    let err = '';
    await act(async () => {
      try {
        await result.current.login('admin', 'wrong');
      } catch (e) {
        err = (e as Error).message;
      }
    });
    expect(err).toBe('Invalid username or password');
    expect(result.current.token).toBe('');
    expect(localStorage.getItem('agent_token')).toBeNull();
  });

  it('logout clears the token', async () => {
    vi.stubGlobal('fetch', vi.fn().mockResolvedValue(
      jsonResponse({token: 't', username: 'a', expires_in_hours: 12}),
    ));
    const {result} = renderHook(() => useAuth(), {wrapper: AuthProvider});
    await act(async () => { await result.current.login('a', 'p'); });
    act(() => result.current.logout());
    expect(result.current.token).toBe('');
    expect(localStorage.getItem('agent_token')).toBeNull();
  });
});
