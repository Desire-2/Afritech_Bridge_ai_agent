import {useQuery} from '@tanstack/react-query';
import {listJobOpportunities} from '../api';
import {JobItem} from '../types';
import {deadlineInfo, formatDate} from '../utils/format';
import {Card, Chip, EmptyState, LoadingBlock, SectionTitle} from '../components/ui';
import {PageIntro} from '../components/panels';

export default function JobsView() {
  const jobs = useQuery({queryKey: ['jobs'], queryFn: ({signal}) => listJobOpportunities({signal})});

  if (jobs.isLoading) return <LoadingBlock label="Loading job intelligence…" />;
  const all: JobItem[] = jobs.data ?? [];

  const byCategory = new Map<string, JobItem[]>();
  for (const j of all) {
    const k = j.category || 'Other';
    if (!byCategory.has(k)) byCategory.set(k, []);
    byCategory.get(k)!.push(j);
  }

  return (
    <>
      <PageIntro title="Job intelligence" sub="Structured vacancies discovered by the job-search agent — potential placement partners." />
      {all.length === 0 && (
        <Card style={{marginTop: 12}}>
          <EmptyState title="No job openings discovered yet" hint="The agent uses structured job search during discovery." />
        </Card>
      )}
      {[...byCategory.entries()].map(([cat, list]) => (
        <Card key={cat} style={{marginTop: 12}}>
          <SectionTitle>{cat} ({list.length})</SectionTitle>
          {list.map((j) => (
            <div className="mini-stat" key={j.id} style={{alignItems: 'flex-start'}}>
              <div>
                <b>{j.title}</b>
                <div className="small muted">
                  {j.company || ''}{j.country ? ` · ${j.country}` : ''}
                  {j.employment_type ? ` · ${j.employment_type}` : ''}
                </div>
                <div className="row-flex" style={{marginTop: 4}}>
                  {j.posted_at && <span className="small muted">posted {formatDate(j.posted_at)}</span>}
                  {j.deadline && <Chip tone={deadlineInfo(j.deadline).kind === 'EXPIRED' ? 'r' : 'b'}>{deadlineInfo(j.deadline).label}</Chip>}
                  {j.url && <a className="link small" href={j.url} target="_blank" rel="noopener noreferrer">posting ↗</a>}
                </div>
              </div>
            </div>
          ))}
        </Card>
      ))}
    </>
  );
}
