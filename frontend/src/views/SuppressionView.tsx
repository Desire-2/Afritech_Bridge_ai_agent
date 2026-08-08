import {useEffect, useState} from 'react';
import {api} from '../api';
import {SuppressionEntry} from '../types';

export default function SuppressionView() {
  const [rows, setRows] = useState<SuppressionEntry[] | null>(null);
  const [error, setError] = useState('');

  useEffect(() => {
    api
      .suppression()
      .then(setRows)
      .catch((e) => setError(e.message));
  }, []);

  if (error) return <div className="card empty error">Failed to load suppression list: {error}</div>;
  if (!rows) return <div className="empty"><span className="spin" /> Loading…</div>;

  return (
    <div className="card">
      <h3>Suppression list — anti-spam (unsubscribes, bounces, complaints)</h3>
      <div className="table-wrap">
        <table>
          <thead>
            <tr>
              <th>Kind</th>
              <th>Value</th>
              <th>Reason</th>
              <th>Source</th>
            </tr>
          </thead>
          <tbody>
            {rows.map((r, i) => (
              <tr key={i}>
                <td><span className="chip">{r.kind}</span></td>
                <td>{r.value}</td>
                <td>{r.reason}</td>
                <td className="small muted">{r.source}</td>
              </tr>
            ))}
            {rows.length === 0 && (
              <tr><td colSpan={4} className="empty">Suppression list is empty</td></tr>
            )}
          </tbody>
        </table>
      </div>
      <p className="small muted" style={{marginTop: 12}}>
        Contacts on this list are never contacted again — by email or domain.
      </p>
    </div>
  );
}
