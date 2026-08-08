// ---------------------------------------------------------------------------
// Lightweight charts (recharts) — dark theme matching the dashboard palette.
//   <ScoreDistributionChart leads>   — lead score bands 0-39 … 90-100
//   <PipelineFunnel pipeline>        — forward funnel stages
//   <RepliesOverTimeChart days>      — replies per day (last 14 days)
// ---------------------------------------------------------------------------

import {
  Area,
  AreaChart,
  Bar,
  BarChart,
  CartesianGrid,
  Cell,
  Funnel,
  FunnelChart,
  LabelList,
  ResponsiveContainer,
  Tooltip,
  XAxis,
  YAxis,
} from 'recharts';
import {Lead, RepliesByDay} from './types';

export const C = {
  accent: '#1ab3a8',
  accent2: '#f47c20',
  good: '#34d399',
  warn: '#fbbf24',
  bad: '#f87171',
  grid: '#1e2a4a',
  text: '#8fa3c8',
  funnel: ['#1ab3a8', '#2aa5b6', '#3a97c4', '#4a89d2', '#5a7be0', '#6f6fee', '#9457e6'],
};

// ---- Shared dark tooltip ---------------------------------------------------
interface TipProps {
  active?: boolean;
  payload?: {name?: string | number; value?: number; color?: string}[];
  label?: string | number;
  prefix?: string;
}

function ChartTip({active, payload, label, prefix}: TipProps) {
  if (!active || !payload || payload.length === 0) return null;
  const p = payload[0];
  return (
    <div className="chart-tip">
      {label !== undefined && label !== '' && <div className="chart-tip-label">{label}</div>}
      <div>
        <span className="chart-tip-dot" style={{background: p.color || C.accent}} />
        {p.name}: <b>{prefix || ''}{p.value?.toLocaleString() ?? '—'}</b>
      </div>
    </div>
  );
}

// ---- Lead score distribution (spec §7 bands) --------------------------------
export const SCORE_BANDS = [
  {label: '0–39', low: 0, high: 39, color: C.bad, note: 'Ignore'},
  {label: '40–59', low: 40, high: 59, color: C.warn, note: 'Low'},
  {label: '60–74', low: 60, high: 74, color: '#3a97c4', note: 'Medium'},
  {label: '75–89', low: 75, high: 89, color: C.accent, note: 'High'},
  {label: '90–100', low: 90, high: 100, color: C.good, note: 'Extreme'},
];

export function ScoreDistributionChart({leads}: {leads: Lead[]}) {
  const data = SCORE_BANDS.map((b) => ({
    name: b.label,
    full: `${b.label} · ${b.note}`,
    count: leads.filter((l) => l.lead_score >= b.low && l.lead_score <= b.high).length,
    color: b.color,
  }));
  const total = leads.length;

  if (total === 0) {
    return (
      <div className="empty">
        No leads yet — run the daily cycle from About and the distribution will appear here.
      </div>
    );
  }

  return (
    <div style={{width: '100%', height: 240}}>
      <ResponsiveContainer width="100%" height="100%">
        <BarChart data={data} margin={{top: 10, right: 10, left: -22, bottom: 0}}>
          <CartesianGrid stroke={C.grid} strokeDasharray="3 3" vertical={false} />
          <XAxis
            dataKey="name"
            tick={{fill: C.text, fontSize: 11}}
            axisLine={{stroke: C.grid}}
            tickLine={false}
          />
          <YAxis
            allowDecimals={false}
            tick={{fill: C.text, fontSize: 11}}
            axisLine={false}
            tickLine={false}
          />
          <Tooltip cursor={{fill: 'rgba(26, 179, 168, 0.06)'}} content={<ChartTip />} />
          <Bar dataKey="count" radius={[5, 5, 0, 0]} maxBarSize={52}>
            {data.map((d) => (
              <Cell key={d.name} fill={d.color} />
            ))}
            <LabelList dataKey="count" position="top" fill={C.text} fontSize={11} />
          </Bar>
        </BarChart>
      </ResponsiveContainer>
    </div>
  );
}

// ---- Pipeline funnel (spec §45) ---------------------------------------------
export const FUNNEL_STAGES = ['DISCOVERED', 'RESEARCHING', 'QUALIFIED', 'CONTACTED', 'ENGAGED', 'MEETING', 'PROPOSAL'];

export function PipelineFunnel({pipeline}: {pipeline: Record<string, number>}) {
  const data = FUNNEL_STAGES.map((s, i) => ({
    name: s,
    value: pipeline[s] || 0,
    fill: C.funnel[i % C.funnel.length],
  }));

  if (data.every((d) => d.value === 0)) {
    return (
      <div className="empty">
        Nothing in the pipeline yet — new leads start at DISCOVERED after the daily cycle.
      </div>
    );
  }

  return (
    <div style={{width: '100%', height: 280}}>
      <ResponsiveContainer width="100%" height="100%">
        <FunnelChart margin={{top: 8, right: 8, bottom: 8, left: 8}}>
          <Tooltip content={<ChartTip />} />
          <Funnel dataKey="value" data={data} isAnimationActive reversed />
        </FunnelChart>
      </ResponsiveContainer>
      <div className="row-flex" style={{justifyContent: 'center', gap: 14, marginTop: 4}}>
        {data.map((d) => (
          <span className="funnel-legend" key={d.name}>
            <span className="chart-tip-dot" style={{background: d.fill}} />
            <span className="small muted">{d.name} ({d.value})</span>
          </span>
        ))}
      </div>
    </div>
  );
}

// ---- Replies over time (last N days) ----------------------------------------
export function RepliesOverTimeChart({days}: {days: RepliesByDay[]}) {
  const total = days.reduce((s, d) => s + d.replies, 0);

  if (total === 0) {
    return (
      <div className="empty">
        No replies yet — inbound replies recorded here as they arrive.
      </div>
    );
  }

  return (
    <div style={{width: '100%', height: 240}}>
      <ResponsiveContainer width="100%" height="100%">
        <AreaChart data={days} margin={{top: 10, right: 10, left: -22, bottom: 0}}>
          <defs>
            <linearGradient id="repliesGrad" x1="0" y1="0" x2="0" y2="1">
              <stop offset="0%" stopColor={C.accent} stopOpacity={0.45} />
              <stop offset="100%" stopColor={C.accent} stopOpacity={0.02} />
            </linearGradient>
          </defs>
          <CartesianGrid stroke={C.grid} strokeDasharray="3 3" vertical={false} />
          <XAxis
            dataKey="date"
            tick={{fill: C.text, fontSize: 10}}
            axisLine={{stroke: C.grid}}
            tickLine={false}
            tickFormatter={(d: string) => d.slice(5)}
          />
          <YAxis
            allowDecimals={false}
            tick={{fill: C.text, fontSize: 11}}
            axisLine={false}
            tickLine={false}
          />
          <Tooltip content={<ChartTip />} />
          <Area
            type="monotone"
            dataKey="replies"
            name="Replies"
            stroke={C.accent}
            strokeWidth={2}
            fill="url(#repliesGrad)"
            dot={{r: 3, fill: C.accent, strokeWidth: 0}}
            activeDot={{r: 5}}
          />
        </AreaChart>
      </ResponsiveContainer>
    </div>
  );
}
