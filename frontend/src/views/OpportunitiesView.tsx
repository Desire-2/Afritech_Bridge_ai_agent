import {useEffect, useState} from 'react';
import {api, formatDate} from '../api';
import {OpportunityDashboard, OpportunityItem} from '../types';

export default function OpportunitiesView() {
  const [dash, setDash] = useState<OpportunityDashboard | null>(null);
  const [items, setItems] = useState<OpportunityItem[] | null>(null);
  const [error, setError] = useState('');

  useEffect(() => {
    Promise.all([api.opportunities(), api.opportunityList()])
      .then(([d, i]) => {
        setDash(d);
        setItems(i.opportunities);
      })
      .catch((e) => setError(e.message));
  }, []);

  if (error) return <div className="card empty error">Failed to load opportunities: {error}</div>;
  if (!dash || !items) return <div className="empty"><span className="spin" /> Loading…</div>;

  const jobs = Object.entries(dash.jobs_by_category);
  const typeColors: Record<string, string> = {GRANT: 'g', TENDER: 'o', RFP: 'b'};

  return (
    <div className="grid g-2">
      <div className="card">
        <h3>Grants · Tenders · RFPs</h3>
        {items.length === 0 && <div className="empty">No grants/tenders/RFPs discovered yet</div>}
        {items.map((x) => (
          <div className="mini-stat" key={x.id} style={{alignItems: 'flex-start', gap: 8}}>
            <div>
              <div>
                <span className={`chip ${typeColors[x.type] || ''}`}>{x.type}</span>{' '}
                <b>{x.title}</b>
              </div>
              <div className="small muted">
                {x.organization_name || ''}
                {x.organization_name && x.country ? ' · ' : ''}
                {x.country || ''} · deadline {formatDate(x.deadline)}
              </div>
              {x.url && x.url !== 'example.com' && (
                <a className="link small" href={x.url} target="_blank" rel="noreferrer">source ↗</a>
              )}
            </div>
            <span>
              <span className={`chip ${x.relevance_score >= 60 ? 'g' : 'o'}`}>{x.relevance_score}</span>
            </span>
          </div>
        ))}
      </div>

      <div className="card">
        <h3>Job opportunities by category</h3>
        {jobs.length === 0 && <div className="empty">No job opportunities yet</div>}
        {jobs.map(([k, v]) => (
          <div className="mini-stat" key={k}>
            <span>{k}</span>
            <span><b>{v}</b></span>
          </div>
        ))}
      </div>
    </div>
  );
}
