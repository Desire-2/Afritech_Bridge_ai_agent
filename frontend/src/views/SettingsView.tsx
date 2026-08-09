import {useState} from 'react';
import {Card, SectionTitle} from '../components/ui';
import {PageIntro} from '../components/panels';
import {BUSINESS_TZ} from '../utils/format';

export default function SettingsView() {
  const [cleared, setCleared] = useState(false);

  const clearNotifications = () => {
    localStorage.removeItem('notif_read');
    localStorage.removeItem('agent_username');
    setCleared(true);
    setTimeout(() => setCleared(false), 3000);
  };

  return (
    <>
      <PageIntro title="Settings" sub="Frontend-visible preferences. Secrets are never exposed in the browser." />
      <div className="grid g-2" style={{marginTop: 14}}>
        <Card>
          <SectionTitle>Presentation</SectionTitle>
          <div className="kv">
            <dt>Time zone</dt><dd>{BUSINESS_TZ} (backend stays UTC; the dashboard converts at presentation)</dd>
            <dt>Realtime</dt><dd>Polling (15–120s) — the backend has no event channel yet; the UI refreshes automatically</dd>
            <dt>Session</dt><dd>Bearer session token stored locally; cleared automatically when it expires</dd>
          </div>
        </Card>
        <Card>
          <SectionTitle>Local preferences</SectionTitle>
          <p className="small muted">These settings live in your browser only.</p>
          <div className="row-flex">
            <button className="btn-ghost" onClick={clearNotifications}>
              Clear notification history & local state
            </button>
          </div>
          {cleared && <p className="small ok" style={{marginTop: 8}}>Local state cleared.</p>}
        </Card>
      </div>
    </>
  );
}
