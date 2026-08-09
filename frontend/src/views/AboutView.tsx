import {useQuery} from '@tanstack/react-query';
import {getHealth} from '../api';
import {formatDateTime} from '../utils/format';
import {Card, LoadingBlock, SectionTitle} from '../components/ui';
import {PageIntro} from '../components/panels';

export default function AboutView() {
  const health = useQuery({queryKey: ['health'], queryFn: ({signal}) => getHealth({signal}), refetchInterval: 30000});

  if (health.isLoading) return <LoadingBlock label="Loading service configuration…" />;
  const h = health.data;

  const rows: [string, string][] = h
    ? [
        ['AI provider', h.ai_provider + (h.ai_configured ? ' (configured)' : ' (offline heuristics)')],
        ['Strong model', h.ai_strong_model || '—'],
        ['Cheap model', h.ai_cheap_model || '—'],
        ['Max tokens', String(h.ai_max_tokens ?? '—')],
        ['Rate-limit retry', h.rate_limit_retry_minutes ? `every ${h.rate_limit_retry_minutes} min` : '—'],
        ['Search provider', h.search_provider + (h.search_configured ? '' : ' (seed sources)')],
        ['AgentSearch API', h.agent_search_reachable ? 'reachable' : 'unreachable (fallbacks enabled)'],
        ['Email mode', h.email_mode + (h.can_send_email ? ' — sending enabled' : ' — log / dry-run only')],
        ['Service', h.service],
        ['Server time (Kigali)', formatDateTime(h.time)],
      ]
    : [];

  return (
    <>
      <PageIntro title="Service configuration" sub="Read-only view of the backend configuration exposed by /health." />
      <Card style={{marginTop: 12}}>
        <SectionTitle>Configuration</SectionTitle>
        {rows.length === 0 ? (
          <p className="small muted">Health endpoint unreachable — check the system status panel on the Agent tab.</p>
        ) : (
          <div className="kv">
            {rows.map(([k, v]) => (
              <span key={k} style={{display: 'contents'}}><dt>{k}</dt><dd>{v}</dd></span>
            ))}
          </div>
        )}
      </Card>
    </>
  );
}
