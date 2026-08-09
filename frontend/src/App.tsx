// ---------------------------------------------------------------------------
// Application shell (spec §1/§5/§6/§55/§61):
//   - real router with deep links (browser back/forward, refresh-safe)
//   - login gate with no full-page reload on login failure or session expiry
//   - error boundary with a recoverable fallback
//   - lazy-loaded heavy views so the shell never blocks on the full bundle
// ---------------------------------------------------------------------------

import {Component, lazy, ReactNode, Suspense, useEffect, useState} from 'react';
import {BrowserRouter, Navigate, Route, Routes, useLocation, useNavigate} from 'react-router-dom';
import {AuthProvider, useAuth} from './auth/AuthContext';
import {ActivityWatcher, useActivityFeed, useNotifications, useSystemStatus} from './realtime';
import {formatTime} from './utils/format';
import {NotificationCenter} from './components/panels';
import {CommandPalette} from './components/CommandPalette';
import Sidebar, {MobileNav} from './components/Sidebar';

// Lazy views (spec §61): charts and heavy screens load on demand.
const OverviewView = lazy(() => import('./views/OverviewView'));
const IntelligenceView = lazy(() => import('./views/IntelligenceView'));
const OpportunitiesView = lazy(() => import('./views/OpportunitiesView'));
const JobsView = lazy(() => import('./views/JobsView'));
const LeadsView = lazy(() => import('./views/LeadsView'));
const LeadDetailView = lazy(() => import('./views/LeadDetailView'));
const OrganizationsView = lazy(() => import('./views/OrganizationsView'));
const OrganizationDetailView = lazy(() => import('./views/OrganizationDetailView'));
const ContactsView = lazy(() => import('./views/ContactsView'));
const OutreachView = lazy(() => import('./views/OutreachView'));
const ConversationsView = lazy(() => import('./views/ConversationsView'));
const ConversationDetailView = lazy(() => import('./views/ConversationDetailView'));
const RunsView = lazy(() => import('./views/RunsView'));
const RunDetailView = lazy(() => import('./views/RunDetailView'));
const ReportsView = lazy(() => import('./views/ReportsView'));
const AnalyticsView = lazy(() => import('./views/AnalyticsView'));
const AttentionView = lazy(() => import('./views/AttentionView'));
const MarketView = lazy(() => import('./views/MarketView'));
const AgentView = lazy(() => import('./views/AgentView'));
const SuppressionView = lazy(() => import('./views/SuppressionView'));
const SettingsView = lazy(() => import('./views/SettingsView'));
const AboutView = lazy(() => import('./views/AboutView'));

// ---- Error boundary (spec §55) ------------------------------------------------
class ErrorBoundary extends Component<{children: ReactNode; onReset: () => void}, {error: Error | null}> {
  state = {error: null as Error | null};

  static getDerivedStateFromError(error: Error) {
    return {error};
  }

  componentDidCatch(error: Error) {
    // Lightweight structured logging (spec §112) — never secrets.
    console.error('[afritech-frontend]', {route: window.location.pathname, message: error.message});
  }

  render() {
    if (this.state.error) {
      return (
        <div className="gate">
          <div className="gate-card">
            <div className="gate-logo">⚠️</div>
            <h1>Something went wrong</h1>
            <p className="muted">This view could not be displayed.</p>
            <p className="small muted" style={{wordBreak: 'break-word'}}>{this.state.error.message}</p>
            <div className="row-flex" style={{justifyContent: 'center', marginTop: 16}}>
              <button className="btn" onClick={() => { this.setState({error: null}); this.props.onReset(); }}>Retry</button>
              <button className="btn-ghost" onClick={() => { this.setState({error: null}); this.props.onReset(); }}>Return to Overview</button>
            </div>
          </div>
        </div>
      );
    }
    return this.props.children;
  }
}

// ---- Login gate (spec Fix 2/§4) --------------------------------------------------
function LoginGate({reason}: {reason?: string}) {
  const {login, clearSessionExpired} = useAuth();
  const navigate = useNavigate();
  const [username, setUsername] = useState('');
  const [password, setPassword] = useState('');
  const [error, setError] = useState('');
  const [busy, setBusy] = useState(false);

  const submit = async (e: React.FormEvent) => {
    e.preventDefault();
    setError('');
    setBusy(true);
    try {
      await login(username.trim(), password);
      clearSessionExpired();
      navigate('/overview', {replace: true});
    } catch (err) {
      // 401 "Invalid username or password", 429 throttle, network, …
      setError((err as Error).message || 'Login failed');
      setBusy(false);
    }
  };

  return (
    <div className="gate">
      <div className="gate-card">
        <div className="gate-logo">🤖</div>
        <h1>AfriTech Bridge AI Agent</h1>
        <p className="muted">Sign in to open the command center.</p>
        {reason === 'expired' && (
          <p className="small" style={{color: 'var(--warn)', marginBottom: 8}}>
            Your session expired — please sign in again. Nothing was reloaded or lost.
          </p>
        )}
        <form onSubmit={submit} className="gate-form">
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
          {error && (
            <div className="small error" role="alert">{error}</div>
          )}
          <button type="submit" className="btn" disabled={busy}>
            {busy ? 'Signing in…' : 'Sign in'}
          </button>
        </form>
        <p className="small muted">Session tokens are stored locally and expire automatically.</p>
      </div>
    </div>
  );
}

// ---- Shell ------------------------------------------------------------------------
function Shell() {
  const {logout} = useAuth();
  const location = useLocation();
  const navigate = useNavigate();
  const {health} = useSystemStatus();
  const activity = useActivityFeed();
  const {unread} = useNotifications();
  const [clock, setClock] = useState(new Date());

  useEffect(() => {
    const id = setInterval(() => setClock(new Date()), 30000);
    return () => clearInterval(id);
  }, []);

  const h = health.data;
  const configured = Boolean(h?.ai_configured && h?.search_configured);
  const dotClass = !h ? 'dot off' : configured ? 'dot' : 'dot warn';
  const agentBusy = (activity.data?.runs ?? []).some((r) => r.status === 'RUNNING');

  return (
    <div className="shell">
      <header className="topbar">
        <div className="brand">
          <span className="brand-icon">🤖</span>
          <div>
            <h1>AfriTech Bridge AI</h1>
            <small>Autonomous business-development command center</small>
          </div>
        </div>
        <div className="topbar-right">
          <div className={`status-pill ${agentBusy ? 'busy' : ''}`} title="Agent + service health">
            <span className={dotClass} />
            <span aria-live="polite">
              {agentBusy ? 'Agent working' : h ? `Agent idle` : 'connecting…'}
              {' · '}
              {h ? `${h.search_provider}${h.search_configured ? '' : ' (seeds)'}` : ''}
              {' · '}
              {h ? `${h.email_mode}` : ''}
            </span>
          </div>
          <span className="small muted kigali-clock" title="Business timezone">
            {formatTime(clock.toISOString())} Kigali
          </span>
          <NotificationCenter />
          <button className="btn-ghost" onClick={() => document.dispatchEvent(new KeyboardEvent('keydown', {key: 'k', ctrlKey: true}))} aria-label="Command palette (Ctrl+K)">
            ⌘K
          </button>
          <button className="btn-ghost" onClick={logout}>Sign out</button>
        </div>
      </header>

      <Sidebar />

      <main className="content">
        <Suspense fallback={<div className="empty"><span className="spin" aria-hidden="true" /> Loading…</div>}>
          <ErrorBoundary key={location.pathname} onReset={() => navigate('/overview')}>
            <Routes>
              <Route path="/" element={<Navigate to="/overview" replace />} />
              <Route path="/overview" element={<OverviewView />} />
              <Route path="/intelligence" element={<IntelligenceView />} />
              <Route path="/opportunities" element={<OpportunitiesView />} />
              <Route path="/grants" element={<OpportunitiesView />} />
              <Route path="/jobs" element={<JobsView />} />
              <Route path="/leads" element={<LeadsView />} />
              <Route path="/leads/:id" element={<LeadDetailView />} />
              <Route path="/organizations" element={<OrganizationsView />} />
              <Route path="/organizations/:id" element={<OrganizationDetailView />} />
              <Route path="/contacts" element={<ContactsView />} />
              <Route path="/outreach" element={<OutreachView />} />
              <Route path="/conversations" element={<ConversationsView />} />
              <Route path="/conversations/:id" element={<ConversationDetailView />} />
              <Route path="/runs" element={<RunsView />} />
              <Route path="/runs/:id" element={<RunDetailView />} />
              <Route path="/reports" element={<ReportsView />} />
              <Route path="/analytics" element={<AnalyticsView />} />
              <Route path="/attention" element={<AttentionView />} />
              <Route path="/market" element={<MarketView />} />
              <Route path="/agent" element={<AgentView />} />
              <Route path="/suppression" element={<SuppressionView />} />
              <Route path="/settings" element={<SettingsView />} />
              <Route path="/about" element={<AboutView />} />
              <Route path="*" element={<Navigate to="/overview" replace />} />
            </Routes>
          </ErrorBoundary>
        </Suspense>
      </main>

      <MobileNav />
      <CommandPalette />
    </div>
  );
}

export default function App() {
  return (
    <AuthProvider>
      <BrowserRouter>
        <Root />
      </BrowserRouter>
    </AuthProvider>
  );
}

function Root() {
  const {token, sessionExpired} = useAuth();
  const authed = Boolean(token) && !sessionExpired;
  return (
    <>
      {/* The watcher only polls while authenticated — no 401 churn on the gate. */}
      {authed && <ActivityWatcher />}
      {authed ? <Shell /> : <LoginGate reason={sessionExpired ? 'expired' : undefined} />}
    </>
  );
}
