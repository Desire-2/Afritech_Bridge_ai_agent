import {Link} from 'react-router-dom';
import {useQuery} from '@tanstack/react-query';
import {listContacts, listOpportunities, listRuns} from '../api';
import {formatRelative, isUrgentWithin} from '../utils/format';
import {Card, Chip, EmptyState, SectionTitle} from '../components/ui';
import {PageIntro} from '../components/panels';

export default function AttentionView() {
  const runs = useQuery({queryKey: ['runs'], queryFn: ({signal}) => listRuns(50, {signal}), refetchInterval: 15000});
  const opps = useQuery({queryKey: ['opportunities'], queryFn: ({signal}) => listOpportunities({signal})});
  const contacts = useQuery({queryKey: ['contacts-check'], queryFn: ({signal}) => listContacts({pageSize: 100}, {signal})});

  const failedRuns = (runs.data ?? []).filter((r) => r.status === 'FAILED' || r.status === 'RETRY_SCHEDULED');
  const urgentOpps = (opps.data?.opportunities ?? []).filter(
    (o) => o.deadline_status === 'CRITICAL' || o.deadline_status === 'URGENT' || isUrgentWithin(o.deadline, 72),
  );
  const unverified = (contacts.data?.items ?? []).filter(
    (c) => ['UNKNOWN', 'INVALID', 'RISKY'].includes(c.verification_state || 'UNKNOWN'),
  );

  const groups: {title: string; tone: string; items: {label: string; sub?: string; link?: string}[]}[] = [
    {
      title: 'Failed or rate-limited agent runs',
      tone: 'r',
      items: failedRuns.map((r) => ({
        label: `${r.agent_name.replace(/_/g, ' ')} — ${r.status}`,
        sub: (r.error || '').slice(0, 120),
        link: `/runs/${r.id}`,
      })),
    },
    {
      title: 'Urgent tender / grant deadlines',
      tone: 'o',
      items: urgentOpps.map((o) => ({
        label: `${o.type} — ${o.title}`,
        sub: `${o.deadline_status} · ${formatRelative(o.deadline)}`,
        link: '/opportunities',
      })),
    },
    {
      title: 'Unverified or risky contacts',
      tone: 'o',
      items: unverified.slice(0, 15).map((c) => ({
        label: `${c.full_name || c.email || 'Contact'} @ ${c.organization.name}`,
        sub: `verification: ${c.verification_state || 'UNKNOWN'}`,
        link: `/organizations/${c.organization.id}`,
      })),
    },
  ];

  const total = groups.reduce((a, g) => a + g.items.length, 0);

  return (
    <>
      <PageIntro
        title="Needs attention"
        sub={`${total} item${total === 1 ? '' : 's'} the agent flagged for human review — the agent reports uncertainty instead of pretending to be fully autonomous.`}
      />
      <div className="grid g-cards" style={{marginTop: 14}}>
        {groups.map((g) => (
          <div className="card" key={g.title}>
            <div className="big" style={{color: g.tone === 'r' ? 'var(--bad)' : 'var(--warn)'}}>{g.items.length}</div>
            <div className="label">{g.title}</div>
          </div>
        ))}
      </div>

      <div className="grid g-2" style={{marginTop: 14}}>
        {groups.map((g) => (
          <Card key={g.title}>
            <SectionTitle>{g.title}</SectionTitle>
            {g.items.length === 0 && <EmptyState title="Nothing here" hint="No items in this category right now." />}
            {g.items.map((it, i) => (
              <div className="attention-row" key={i}>
                <span className={`dot ${g.tone === 'r' ? 'off' : 'warn'}`} aria-hidden="true" />
                {it.link ? (
                  <Link className="link small" to={it.link}>
                    {it.label}
                    {it.sub && <span className="small muted"> — {it.sub}</span>}
                  </Link>
                ) : (
                  <span className="small">{it.label}{it.sub && <span className="small muted"> — {it.sub}</span>}</span>
                )}
              </div>
            ))}
          </Card>
        ))}
        <Card>
          <SectionTitle>What this means</SectionTitle>
          <p className="small">
            These items are safe to leave for the next autonomous cycle, but reviewing them keeps the agent
            honest: failed steps are retried automatically when safe, contacts are only used after verification,
            and deadlines that cannot be met are dropped.
          </p>
          <Chip>Human intervention is optional — the agent continues working regardless.</Chip>
        </Card>
      </div>
    </>
  );
}
