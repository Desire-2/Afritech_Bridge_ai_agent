import {useEffect, useState} from 'react';
import {api, formatDate} from '../api';
import {AgentRun} from '../types';

export default function AgentRunsView() {
  const [runs, setRuns] = useState<AgentRun[] | null>(null);
  const [error, setError] = useState('');

  const load = () => {
    api
      .agentRuns()
      .then(setRuns)
      .catch((e) => setError(e.message));
  };

  useEffect(() => {
    load();
    const id = setInterval(load, 15000);
    return () => clearInterval(id);
  }, []);

  if (error) return <div className="card empty error">Failed to load agent runs: {error}</div>;
  if (!runs) return <div className="empty"><span className="spin" /> Loading…</div>;

  return (
    <div className="card">
      <h3>Recent agent runs (auto-refreshes)</h3>
      <div className="table-wrap">
        <table>
          <thead>
            <tr>
              <th>Agent</th>
              <th>Trigger</th>
              <th>Status</th>
              <th>Items</th>
              <th>Started</th>
              <th>Finished</th>
            </tr>
          </thead>
          <tbody>
            {runs.map((r) => (
              <tr key={r.id}>
                <td>{r.agent_name}</td>
                <td><span className="chip">{r.trigger}</span></td>
                <td>
                  <span className={`chip ${r.status === 'DONE' ? 'g' : r.status === 'FAILED' ? 'r' : ''}`}>
                    {r.status === 'RUNNING' ? <span className="spin" style={{verticalAlign: 'middle', marginRight: 6}} /> : null}
                    {r.status}
                  </span>
                  {r.error && <div className="small error" title={r.error}>{r.error.slice(0, 120)}</div>}
                </td>
                <td>{r.items_processed}</td>
                <td className="small muted">{formatDate(r.started_at)}</td>
                <td className="small muted">{formatDate(r.finished_at)}</td>
              </tr>
            ))}
            {runs.length === 0 && (
              <tr><td colSpan={6} className="empty">No agent runs yet</td></tr>
            )}
          </tbody>
        </table>
      </div>
    </div>
  );
}
