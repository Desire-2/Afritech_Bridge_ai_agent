import {beforeEach, describe, expect, it, vi} from 'vitest';
import {ApiError, clearToken, getToken, onSessionExpiry, request, requestPaged, setToken} from '../api/client';

function jsonResponse(body: unknown, status = 200, headers: Record<string, string> = {}): Response {
  return new Response(JSON.stringify(body), {
    status,
    headers: {'Content-Type': 'application/json', ...headers},
  });
}

describe('api client', () => {
  beforeEach(() => {
    localStorage.clear();
    onSessionExpiry(null);
    vi.restoreAllMocks();
    vi.unstubAllGlobals();
  });

  it('login failure (401, auth:"none") throws an ApiError WITHOUT clearing the token or reloading', async () => {
    setToken('keep-me');
    const reload = vi.fn();
    vi.stubGlobal('location', {...window.location, reload});
    vi.stubGlobal('fetch', vi.fn().mockResolvedValue(
      jsonResponse({detail: 'Invalid username or password'}, 401),
    ));

    await expect(
      request('/api/auth/login', {method: 'POST', auth: 'none', body: '{}'}),
    ).rejects.toMatchObject({status: 401, code: 'auth', message: 'Invalid username or password'});

    expect(getToken()).toBe('keep-me'); // session preserved
    expect(reload).not.toHaveBeenCalled(); // no page reload on login failure
  });

  it('an expired session on an authed endpoint clears the token and notifies, without reloading', async () => {
    setToken('stale-token');
    const reload = vi.fn();
    vi.stubGlobal('location', {...window.location, reload});
    const handler = vi.fn();
    onSessionExpiry(handler);
    vi.stubGlobal('fetch', vi.fn().mockResolvedValue(jsonResponse({detail: 'expired'}, 401)));

    await expect(request('/api/leads')).rejects.toMatchObject({status: 401, code: 'auth'});
    expect(getToken()).toBe(''); // session cleared
    expect(handler).toHaveBeenCalledTimes(1); // app notified to show the gate
    expect(reload).not.toHaveBeenCalled(); // never a full page reload
  });

  it('normalizes server errors: 5xx is retryable, validation is not', async () => {
    vi.stubGlobal('fetch', vi.fn().mockResolvedValue(jsonResponse({detail: 'boom'}, 503)));
    await expect(request('/api/leads')).rejects.toMatchObject({status: 503, code: 'server', retryable: true});

    vi.stubGlobal('fetch', vi.fn().mockResolvedValue(jsonResponse({detail: 'bad request'}, 422)));
    await expect(request('/api/leads')).rejects.toMatchObject({status: 422, code: 'validation', retryable: false});
  });

  it('treats network failures as retryable network errors', async () => {
    vi.stubGlobal('fetch', vi.fn().mockRejectedValue(new TypeError('Failed to fetch')));
    await expect(request('/api/leads')).rejects.toMatchObject({code: 'network', retryable: true});
  });

  it('requestPaged reads X-Total-Count and the body', async () => {
    vi.stubGlobal('fetch', vi.fn().mockResolvedValue(
      jsonResponse([{id: 1}], 200, {'X-Total-Count': '137'}),
    ));
    const paged = await requestPaged<{id: number}>('/api/leads', {page: 2, page_size: 50});
    expect(paged.items).toEqual([{id: 1}]);
    expect(paged.total).toBe(137);
    const called = (fetch as unknown as ReturnType<typeof vi.fn>).mock.calls[0][0] as string;
    expect(called).toContain('page=2');
    expect(called).toContain('page_size=50');
  });

  it('ApiError carries a stable class identity', () => {
    const e = new ApiError(429, 'too many');
    expect(e).toBeInstanceOf(Error);
    expect(e).toBeInstanceOf(ApiError);
    expect(e.code).toBe('rate_limit'); // classified from the status
    expect(e.retryable).toBe(true);
    const net = new ApiError(0, 'offline', 'network', '', true);
    expect(net.code).toBe('network');
    expect(net.retryable).toBe(true);
  });

  it('clearToken() empties the stored session', () => {
    setToken('abc');
    expect(getToken()).toBe('abc');
    clearToken();
    expect(getToken()).toBe('');
  });
});
