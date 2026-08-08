import {useCallback, useEffect, useState} from 'react';
import {api, clearToken, getToken, setToken} from './api';
import {Health} from './types';
import OverviewView from './views/OverviewView';
import PipelineView from './views/PipelineView';
import LeadsView from './views/LeadsView';
import OpportunitiesView from './views/OpportunitiesView';
import OrganizationsView from './views/OrganizationsView';
import ConversationsView from './views/ConversationsView';
import AgentRunsView from './views/AgentRunsView';
import SuppressionView from './views/SuppressionView';
import AboutView from './views/AboutView';

type ViewKey =
  | 'overview'
  | 'pipeline'
  | 'leads'
  | 'opportunities'
  | 'organizations'
  | 'conversations'
  | 'runs'
  | 'suppression'
  | 'about';

const NAV: {key: ViewKey; label: string}[] = [
  {key: 'overview', label: 'Overview'},
  {key: 'pipeline', label: 'Pipeline'},
  {key: 'leads', label: 'Leads'},
  {key: 'opportunities', label: 'Opportunities'},
  {key: 'organizations', label: 'Organizations'},
  {key: 'conversations', label: 'Conversations'},
  {key: 'runs', label: 'Agent health'},
  {key: 'suppression', label: 'Suppression'},
  {key: 'about', label: 'About'},
];

export default function App() {
  const [view, setView] = useState<ViewKey>('overview');
  const [health, setHealth] = useState<Health | null>(null);
  const [authFailed, setAuthFailed] = useState(false);
  // Login form state (username/password, spec §35)
  const [username, setUsername] = useState('');
  const [password, setPassword] = useState('');
  const [loginError, setLoginError] = useState('');
  const [loggingIn, setLoggingIn] = useState(false);
  const [showTokenForm, setShowTokenForm] = useState(false);
  const [tokenDraft, setTokenDraft] = useState('');

  const refreshHealth = useCallback(async () => {
    try {
      const h = await api.health();
      setHealth(h);
    } catch {
      setHealth(null);
    }
  }, []);

  useEffect(() => {
    refreshHealth();
    const id = setInterval(refreshHealth, 30000);
    return () => clearInterval(id);
  }, [refreshHealth]);

  const handleLogin = async (e: React.FormEvent) => {
    e.preventDefault();
    setLoginError('');
    setLoggingIn(true);
    try {
      const res = await api.login(username.trim(), password);
      setToken(res.token);
      setPassword('');
      setAuthFailed(false);
      window.location.reload();
    } catch (err) {
      setLoginError((err as Error).message || 'Login failed');
      setLoggingIn(false);
    }
  };

  const handleTokenSubmit = (e: React.FormEvent) => {
    e.preventDefault();
    setToken(tokenDraft);
    setAuthFailed(false);
    window.location.reload();
  };

  const handleLogout = () => {
    clearToken();
    setAuthFailed(true);
    setUsername('');
    setPassword('');
    setTokenDraft('');
  };

  // ---- Login gate (username/password, spec §35) -------------------------
  if (authFailed || !getToken()) {
    return (
      <div className="gate">
        <div className="gate-card">
          <div className="gate-logo">🤖</div>
          <h1>AfriTech Bridge AI Agent</h1>
          <p className="muted">Sign in with your admin credentials to open the command center.</p>

          {showTokenForm ? (
            <>
              <form onSubmit={handleTokenSubmit} className="gate-form">
                <input
                  type="password"
                  value={tokenDraft}
                  onChange={(e) => setTokenDraft(e.target.value)}
                  placeholder="ADMIN_TOKEN (legacy)"
                  autoFocus
                />
                <button type="submit" className="btn">Unlock dashboard</button>
              </form>
              <button className="btn-ghost gate-switch" onClick={() => setShowTokenForm(false)}>
                ← Back to username & password
              </button>
            </>
          ) : (
            <>
              <form onSubmit={handleLogin} className="gate-form">
                <input
                  type="text"
                  value={username}
                  onChange={(e) => setUsername(e.target.value)}
                  placeholder="Username"
                  autoComplete="username"
                  autoFocus
                />
                <input
                  type="password"
                  value={password}
                  onChange={(e) => setPassword(e.target.value)}
                  placeholder="Password"
                  autoComplete="current-password"
                />
                {loginError && <div className="small error">{loginError}</div>}
                <button type="submit" className="btn" disabled={loggingIn}>
                  {loggingIn ? 'Signing in…' : 'Sign in'}
                </button>
              </form>
              <button className="btn-ghost gate-switch" onClick={() => setShowTokenForm(true)}>
                Use ADMIN_TOKEN instead
              </button>
            </>
          )}

          <p className="small muted">Your session token is stored locally in your browser.</p>
        </div>
      </div>
    );
  }

  const configured = Boolean(health?.ai_configured && health?.search_configured);
  const dotClass = !health ? 'dot off' : configured ? 'dot' : 'dot warn';

  const renderView = () => {
    switch (view) {
      case 'overview':
        return <OverviewView onNavigate={setView} />;
      case 'pipeline':
        return <PipelineView />;
      case 'leads':
        return <LeadsView />;
      case 'opportunities':
        return <OpportunitiesView />;
      case 'organizations':
        return <OrganizationsView />;
      case 'conversations':
        return <ConversationsView />;
      case 'runs':
        return <AgentRunsView />;
      case 'suppression':
        return <SuppressionView />;
      case 'about':
        return <AboutView />;
      default:
        return null;
    }
  };

  return (
    <div className="shell">
      <header className="topbar">
        <div className="brand">
          <span className="brand-icon">🤖</span>
          <div>
            <h1>AfriTech Bridge AI Agent</h1>
            <small>Autonomous research · lead generation · outreach · opportunity intelligence</small>
          </div>
        </div>
        <div className="topbar-right">
          <div className="status-pill" title={health?.service || 'connecting…'}>
            <span className={dotClass} />
            <span>
              {health ? `AI:${health.ai_provider}${health.ai_configured ? ' ✓' : ' offline'}` : 'connecting…'}
              {' · '}
              {health ? `Search:${health.search_provider}` : ''}
              {' · '}
              {health ? `Email:${health.email_mode}` : ''}
            </span>
          </div>
          <button className="btn-ghost" onClick={handleLogout}>Sign out</button>
        </div>
      </header>

      <nav className="sidebar">
        {NAV.map((item) => (
          <button
            key={item.key}
            className={view === item.key ? 'nav-item active' : 'nav-item'}
            onClick={() => setView(item.key)}
          >
            {item.label}
          </button>
        ))}
      </nav>

      <main className="content">
        <div key={view} className="view-fade">{renderView()}</div>
      </main>
    </div>
  );
}
