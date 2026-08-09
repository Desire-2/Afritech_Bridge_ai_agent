// ---------------------------------------------------------------------------
// Authentication state (spec Fix 2/§4):
//   - login() never reloads the page; failures surface as messages on the form
//   - session expiry (401/403 on authed endpoints) clears the token and shows
//     a session-expired gate — again without a full page reload
//   - the legacy ADMIN_TOKEN UI option is removed; bearer sessions only
// ---------------------------------------------------------------------------

import {createContext, useCallback, useContext, useEffect, useMemo, useState} from 'react';
import {ApiError, clearToken, getToken, onSessionExpiry, setToken} from '../api';
import {login as apiLogin} from '../api/auth';

interface AuthState {
  token: string;
  username: string;
  sessionExpired: boolean;
  login: (username: string, password: string) => Promise<string>;
  logout: () => void;
  clearSessionExpired: () => void;
}

const AuthContext = createContext<AuthState | null>(null);

export function AuthProvider({children}: {children: React.ReactNode}) {
  const [token, setTokenState] = useState<string>(() => getToken());
  const [username, setUsername] = useState<string>(() => localStorage.getItem('agent_username') || '');
  const [sessionExpired, setSessionExpired] = useState(false);

  useEffect(() => {
    onSessionExpiry(() => setSessionExpired(true));
    return () => onSessionExpiry(null);
  }, []);

  const login = useCallback(async (user: string, pass: string) => {
    const res = await apiLogin(user, pass); // throws ApiError on bad credentials
    setToken(res.token);
    setTokenState(res.token);
    setUsername(res.username);
    localStorage.setItem('agent_username', res.username);
    setSessionExpired(false);
    return res.username;
  }, []);

  const logout = useCallback(() => {
    clearToken();
    localStorage.removeItem('agent_username');
    setTokenState('');
    setUsername('');
  }, []);

  const clearSessionExpired = useCallback(() => setSessionExpired(false), []);

  const value = useMemo<AuthState>(
    () => ({token, username, sessionExpired, login, logout, clearSessionExpired}),
    [token, username, sessionExpired, login, logout, clearSessionExpired],
  );

  return <AuthContext.Provider value={value}>{children}</AuthContext.Provider>;
}

export function useAuth(): AuthState {
  const ctx = useContext(AuthContext);
  if (!ctx) throw new Error('useAuth must be used inside <AuthProvider>');
  return ctx;
}

export {ApiError};
