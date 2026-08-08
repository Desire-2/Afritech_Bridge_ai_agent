import {useEffect, useState} from 'react';
import {api, formatDate} from '../api';
import {Organization} from '../types';

export default function OrganizationsView() {
  const [orgs, setOrgs] = useState<Organization[] | null>(null);
  const [error, setError] = useState('');

  useEffect(() => {
    api
      .organizations()
      .then(setOrgs)
      .catch((e) => setError(e.message));
  }, []);

  if (error) return <div className="card empty error">Failed to load organizations: {error}</div>;
  if (!orgs) return <div className="empty"><span className="spin" /> Loading…</div>;

  return (
    <div className="card">
      <h3>Discovered organizations ({orgs.length})</h3>
      <div className="table-wrap">
        <table>
          <thead>
            <tr>
              <th>Organization</th>
              <th>Country</th>
              <th>Type</th>
              <th>Source</th>
              <th>Contacts</th>
              <th>Found</th>
            </tr>
          </thead>
          <tbody>
            {orgs.map((o) => (
              <tr key={o.id}>
                <td>
                  <b>{o.name}</b>
                  {o.domain && (
                    <div>
                      <a className="link small" href={o.website || undefined} target="_blank" rel="noreferrer">
                        {o.domain}
                      </a>
                    </div>
                  )}
                </td>
                <td>{o.country || '—'}</td>
                <td>{o.org_type || '—'}</td>
                <td>
                  <span className="chip">{o.source || 'web'}</span>
                  {o.is_demo && <span className="chip o">demo</span>}
                </td>
                <td>
                  {(o.contacts || []).map((c) => (
                    <span className="chip" key={c.id}>{c.full_name || c.email || c.role || 'contact'}</span>
                  )) || '—'}
                </td>
                <td className="small muted">{formatDate(o.created_at)}</td>
              </tr>
            ))}
            {orgs.length === 0 && (
              <tr><td colSpan={6} className="empty">No organizations discovered yet</td></tr>
            )}
          </tbody>
        </table>
      </div>
    </div>
  );
}
