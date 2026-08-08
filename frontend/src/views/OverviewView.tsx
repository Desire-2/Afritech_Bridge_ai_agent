import {useEffect, useState} from 'react';
import {api, formatValue, STAGES, stageClass} from '../api';
import {Lead, Overview} from '../types';
import {PipelineFunnel, RepliesOverTimeChart, ScoreDistributionChart} from '../charts';

const AREA_LABELS: Record<string, string> = {
  software: 'Software dev',
  training: 'Tech education',
  job_placement: 'Job placement',
  rural_digital_skills: 'Rural skills',
  advertising: 'Advertising',
  opportunity_intelligence: 'Opp. intelligence',
  consulting: 'Consulting',
};

export default function OverviewView({onNavigate}: {onNavigate: (v: 'pipeline') => void}) {
  const [data, setData] = useState<Overview | null>(null);
  const [leads, setLeads] = useState<Lead[]>([]);
  const [error, setError] = useState('');

  useEffect(() => {
    api
      .overview()
      .then(setData)
      .catch((e) => setError(e.message));
    api
      .leads(500)
      .then(setLeads)
      .catch(() => setLeads([])); // score chart is best-effort
  }, []);

  if (error) return <div className="card empty error">Failed to load overview: {error}</div>;
  if (!data) return <div className="empty"><span className="spin" /> Loading…</div>;

  const t = data.totals;
  const cards = [
    {label: 'Total leads', v: t.total_leads, cls: ''},
    {label: 'Qualified (≥60)', v: t.qualified, cls: 'green'},
    {label: 'Outreach sent', v: t.outreach_sent, cls: ''},
    {label: 'Replies', v: t.replies, cls: ''},
    {label: 'Positive replies', v: t.positive_replies, cls: 'green'},
    {label: 'Engaged', v: t.engaged, cls: ''},
    {label: 'Meetings/Proposals', v: t.meetings, cls: ''},
    {label: 'Won', v: t.won, cls: 'green'},
    {label: 'Pipeline (est.)', v: formatValue(t.pipeline_estimated_value, t.pipeline_currency), cls: 'gold'},
  ];

  const today = data.today;
  const todayItems = [
    {label: 'New organizations', v: today.new_organizations},
    {label: 'New leads', v: today.new_leads},
    {label: 'Outreach sent today', v: today.outreach_sent_today},
    {label: 'Replies today', v: today.replies_today},
  ];

  const max = Math.max(1, ...STAGES.map((s) => data.pipeline[s] || 0));
  const areas = Object.entries(data.by_area);

  return (
    <>
      <div className="grid g-cards">
        {cards.map((c) => (
          <div className="card" key={c.label}>
            <div className={`big ${c.cls}`}>{c.v}</div>
            <div className="label">{c.label}</div>
          </div>
        ))}
      </div>

      <div className="section-title">What did my AI agent find today?</div>
      <div className="grid g-cards">
        {todayItems.map((c) => (
          <div className="card" key={c.label}>
            <div className="big">{c.v}</div>
            <div className="label">{c.label}</div>
          </div>
        ))}
      </div>

      <div className="grid g-2" style={{marginTop: 14}}>
        <div className="card">
          <h3>Lead score distribution</h3>
          <ScoreDistributionChart leads={leads} />
        </div>
        <div className="card">
          <h3>Replies over time (14 days)</h3>
          <RepliesOverTimeChart days={data.replies_by_day || []} />
        </div>
      </div>

      <div className="grid g-2" style={{marginTop: 14}}>
        <div className="card">
          <h3>Pipeline funnel</h3>
          <PipelineFunnel pipeline={data.pipeline} />
        </div>
        <div className="card">
          <h3>Leads by business area</h3>
          {STAGES.map((s) => {
            const n = data.pipeline[s] || 0;
            return (
              <div key={s}>
                <div className="mini-stat">
                  <span className={stageClass(s)}>{s}</span>
                  <span><b>{n}</b></span>
                </div>
                <div className="bar"><span style={{width: `${(n / max) * 100}%`}} /></div>
              </div>
            );
          })}
        </div>
        <div className="card">
          <h3>Leads by business area</h3>
          {areas.length ? (
            areas.map(([k, v]) => (
              <div className="mini-stat" key={k}>
                <span>{AREA_LABELS[k] || k}</span>
                <span><b>{v}</b></span>
              </div>
            ))
          ) : (
            <div className="empty">No qualified leads yet</div>
          )}
          <div style={{marginTop: 14}}>
            <button className="btn" onClick={() => onNavigate('pipeline')}>View pipeline</button>
          </div>
        </div>
      </div>
    </>
  );
}
