import {useEffect, useState} from 'react';
import {api, formatDate} from '../api';
import {Conversation} from '../types';

export default function ConversationsView() {
  const [convs, setConvs] = useState<Conversation[] | null>(null);
  const [error, setError] = useState('');

  useEffect(() => {
    api
      .conversations()
      .then(setConvs)
      .catch((e) => setError(e.message));
  }, []);

  if (error) return <div className="card empty error">Failed to load conversations: {error}</div>;
  if (!convs) return <div className="empty"><span className="spin" /> Loading…</div>;

  return (
    <div className="card">
      <h3>Conversations ({convs.length})</h3>
      <div className="table-wrap">
        <table>
          <thead>
            <tr>
              <th>Subject</th>
              <th>Status</th>
              <th>Channel</th>
              <th>Lead</th>
              <th>Last message</th>
            </tr>
          </thead>
          <tbody>
            {convs.map((c) => (
              <tr key={c.id}>
                <td>{c.subject || '—'}</td>
                <td><span className={`chip ${c.status === 'ACTIVE' ? 'g' : c.status === 'CLOSED' ? 'r' : ''}`}>{c.status}</span></td>
                <td>{c.channel}</td>
                <td>{c.lead_id ? `#${c.lead_id}` : '—'}</td>
                <td className="small muted">{formatDate(c.last_message_at)}</td>
              </tr>
            ))}
            {convs.length === 0 && (
              <tr><td colSpan={5} className="empty">No conversations yet — outreach replies will appear here</td></tr>
            )}
          </tbody>
        </table>
      </div>
    </div>
  );
}
