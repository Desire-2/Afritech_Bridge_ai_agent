import {useEffect, useRef, useState} from 'react';
import {api, formatDate, formatValue, stageClass} from '../api';
import {Lead, LeadDetail} from '../types';

export default function LeadsView() {
  const [leads, setLeads] = useState<Lead[] | null>(null);
  const [selectedId, setSelectedId] = useState<number | null>(null);
  const [detail, setDetail] = useState<LeadDetail | null>(null);
  const [listError, setListError] = useState('');
  const [detailError, setDetailError] = useState('');
  const [loadingDetail, setLoadingDetail] = useState(false);
  // Guards against a stale response overwriting the drawer when the user
  // clicks a different lead while a fetch is still in flight.
  const selectedRef = useRef<number | null>(null);

  useEffect(() => {
    api
      .leads()
      .then(setLeads)
      .catch((e) => setListError(e.message));
  }, []);

  const openDetail = async (id: number) => {
    selectedRef.current = id;
    setSelectedId(id);
    setDetail(null);
    setDetailError('');
    setLoadingDetail(true);
    try {
      const d = await api.leadDetail(id);
      if (selectedRef.current === id) {
        setDetail(d);
        setLoadingDetail(false);
      }
    } catch (e) {
      if (selectedRef.current === id) {
        setDetailError('Failed to load lead detail: ' + (e as Error).message);
        setLoadingDetail(false);
      }
    }
  };

  if (listError) return <div className="card empty error">Failed to load leads: {listError}</div>;
  if (!leads) return <div className="empty"><span className="spin" /> Loading…</div>;

  return (
    <div className="grid" style={{gridTemplateColumns: selectedId ? '1.4fr 1fr' : '1fr'}}>
      <div className="card">
        <h3>All leads ({leads.length})</h3>
        <div className="table-wrap">
          <table>
            <thead>
              <tr>
                <th>Score</th>
                <th>Lead</th>
                <th>Category</th>
                <th>Service</th>
                <th>Stage</th>
                <th>Est. value</th>
              </tr>
            </thead>
            <tbody>
              {leads.map((l) => {
                const scoreCls = l.lead_score >= 75 ? '' : l.lead_score >= 60 ? 'low' : 'ignore';
                const active = l.id === selectedId;
                return (
                  <tr
                    key={l.id}
                    className={active ? 'clickable row-active' : 'clickable'}
                    onClick={() => openDetail(l.id)}
                  >
                    <td>
                      <span className={`score ${scoreCls}`}>{l.lead_score}</span>
                      <div className="bar"><span style={{width: `${l.lead_score}%`}} /></div>
                    </td>
                    <td>
                      <b>{l.title}</b>
                      {l.opportunity_summary && (
                        <div className="small muted">{l.opportunity_summary}</div>
                      )}
                    </td>
                    <td>
                      {(l.category || []).map((c) => (
                        <span className="chip" key={c}>{c}</span>
                      ))}
                    </td>
                    <td>{l.service_offer || '—'}</td>
                    <td><span className={stageClass(l.stage)}>{l.stage}</span></td>
                    <td>{formatValue(l.estimated_value, l.estimated_value_currency)}</td>
                  </tr>
                );
              })}
              {leads.length === 0 && (
                <tr><td colSpan={6} className="empty">No leads yet — run the daily cycle from About</td></tr>
              )}
            </tbody>
          </table>
        </div>
      </div>

      {selectedId && (
        <div className="card">
          <h3>Lead #{selectedId} — full activity timeline</h3>

          {loadingDetail && (
            <div className="empty">
              <span className="spin" /> Loading lead detail…
            </div>
          )}

          {detailError && !loadingDetail && (
            <div className="empty error">{detailError}</div>
          )}

          {detail && !loadingDetail && !detailError && (
            <>
              <div className="kv">
                <dt>Stage</dt><dd><span className={stageClass(detail.stage)}>{detail.stage}</span></dd>
                <dt>Score</dt><dd><span className="score">{detail.lead_score}</span> / 100</dd>
                <dt>Confidence</dt><dd>{detail.confidence_score}%</dd>
                <dt>Priority</dt><dd>{detail.priority || '—'}</dd>
                <dt>Est. value</dt>
                <dd>{formatValue(detail.estimated_value, detail.estimated_value_currency)}</dd>
                <dt>Value note</dt><dd className="small muted">{detail.value_estimate_note || '—'}</dd>
                <dt>Validation</dt><dd>{detail.validation_status || '—'}</dd>
              </div>

              {detail.organization && (
                <>
                  <div className="section-title">Organization</div>
                  <div className="kv">
                    <dt>Name</dt><dd>{detail.organization.name}</dd>
                    <dt>Website</dt>
                    <dd>
                      {detail.organization.website ? (
                        <a className="link" href={detail.organization.website} target="_blank" rel="noreferrer">
                          {detail.organization.website}
                        </a>
                      ) : '—'}
                    </dd>
                    <dt>Country</dt><dd>{detail.organization.country || '—'}</dd>
                    <dt>Type</dt><dd>{detail.organization.org_type || '—'}</dd>
                    <dt>Contacts</dt>
                    <dd>
                      {(detail.organization.contacts || []).map((c) => (
                        <span className="chip" key={c.id}>
                          {c.full_name || c.email || c.role || 'contact'}
                        </span>
                      ))}
                    </dd>
                  </div>
                </>
              )}

              <div className="section-title">Timeline</div>
              <div className="timeline">
                {detail.timeline.map((ev, i) => (
                  <div className="tl-item" key={i}>
                    <span className="tl-dot" />
                    <div>
                      <div className="tl-event">{ev.event_type}</div>
                      <div className="small muted">{ev.detail}</div>
                      <div className="small" style={{color: 'var(--muted)', opacity: 0.7}}>{formatDate(ev.created_at)}</div>
                    </div>
                  </div>
                ))}
                {detail.timeline.length === 0 && <div className="empty">No timeline events yet</div>}
              </div>

              <div className="section-title">Messages</div>
              <div className="mini-stat" style={{flexDirection: 'column'}}>
                {(detail.messages || []).map((m) => (
                  <div key={m.id} className="mini-stat">
                    <span>
                      <span className={`chip ${m.direction === 'inbound' ? 'b' : ''}`}>{m.direction}</span>{' '}
                      {m.subject || '—'}
                    </span>
                    <span className="small muted">{m.status} · {formatDate(m.sent_at)}</span>
                  </div>
                ))}
                {(detail.messages || []).length === 0 && <div className="empty">No messages yet</div>}
              </div>
            </>
          )}
        </div>
      )}
    </div>
  );
}
