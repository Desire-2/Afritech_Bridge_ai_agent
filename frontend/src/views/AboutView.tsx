import {useEffect, useState} from 'react';
import {api} from '../api';
import {Health} from '../types';

export default function AboutView() {
  const [health, setHealth] = useState<Health | null>(null);
  const [busy, setBusy] = useState<'daily' | 'discovery' | null>(null);
  const [result, setResult] = useState('');

  useEffect(() => {
    api.health().then(setHealth).catch(() => setHealth(null));
  }, []);

  const run = async (kind: 'daily' | 'discovery') => {
    setBusy(kind);
    setResult(`Running ${kind === 'daily' ? 'the daily cycle' : 'discovery'}…`);
    try {
      const r = kind === 'daily' ? await api.runDaily() : await api.runDiscovery();
      setResult(
        `Done. ${Object.entries(r.result || {})
          .map(([k, v]) => `${k}: ${typeof v === 'object' ? JSON.stringify(v).slice(0, 100) : v}`)
          .join(' · ')}`,
      );
    } catch (e) {
      setResult('Error: ' + (e as Error).message);
    } finally {
      setBusy(null);
    }
  };

  const rows = health
    ? [
        ['AI provider', health.ai_provider + (health.ai_configured ? ' (configured)' : ' (offline heuristics)')],
        ['Search provider', health.search_provider + (health.search_configured ? '' : ' (seed sources)')],
        ['Email mode', health.email_mode + (health.can_send_email ? ' — sending enabled' : ' — dry-run / log only')],
        ['Service', health.service],
        ['Server time', new Date(health.time).toLocaleString()],
      ]
    : [];

  return (
    <div className="grid g-2">
      <div className="card">
        <h3>Service configuration</h3>
        <div className="kv">
          {rows.map(([k, v]) => (
            <span key={k} style={{display: 'contents'}}>
              <dt>{k}</dt>
              <dd>{v}</dd>
            </span>
          ))}
        </div>
      </div>

      <div className="card">
        <h3>Manual control</h3>
        <p className="small muted" style={{marginBottom: 12}}>
          Trigger agent workflows immediately. Every run is recorded in Agent health and audited.
        </p>
        <div className="row-flex">
          <button className="btn" disabled={busy !== null} onClick={() => run('daily')}>
            {busy === 'daily' ? 'Running…' : 'Run daily cycle'}
          </button>
          <button className="btn" disabled={busy !== null} onClick={() => run('discovery')}>
            {busy === 'discovery' ? 'Running…' : 'Run discovery now'}
          </button>
        </div>
        {result && <pre className="log" style={{marginTop: 12}}>{result}</pre>}
      </div>
    </div>
  );
}
