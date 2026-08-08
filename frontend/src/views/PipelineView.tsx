import {useEffect, useState} from 'react';
import {api, formatValue, STAGES, stageClass} from '../api';
import {Overview} from '../types';
import {PipelineFunnel} from '../charts';

export default function PipelineView() {
  const [data, setData] = useState<Overview | null>(null);
  const [error, setError] = useState('');

  useEffect(() => {
    api
      .overview()
      .then(setData)
      .catch((e) => setError(e.message));
  }, []);

  if (error) return <div className="card empty error">Failed to load pipeline: {error}</div>;
  if (!data) return <div className="empty"><span className="spin" /> Loading…</div>;

  const counts = STAGES.map((s) => data.pipeline[s] || 0);
  const max = Math.max(1, ...counts);

  return (
    <>
      <div className="card" style={{marginBottom: 14}}>
        <h3>Pipeline funnel — Discovered → … → Proposal</h3>
        <PipelineFunnel pipeline={data.pipeline} />
      </div>

      <div className="card">
        <h3>Pipeline — Discovered → … → Won/Lost</h3>
        {STAGES.map((s, i) => {
        const n = data.pipeline[s] || 0;
        return (
          <div key={s} style={{marginBottom: 14}}>
            <div className="row-flex" style={{justifyContent: 'space-between'}}>
              <span className={stageClass(s)}>{s}</span>
              <span className="muted small">
                {n} lead{n === 1 ? '' : 's'}
                {i > 0 && counts[i - 1] > 0 ? ` · ${Math.round((n / counts[i - 1]) * 100)}% of previous` : ''}
              </span>
            </div>
            <div className="bar" style={{height: 10}}>
              <span style={{width: `${(n / max) * 100}%`}} />
            </div>
          </div>
        );
      })}
      <p className="small muted" style={{marginTop: 10}}>
        Estimated pipeline value:{' '}
        <b className="ok">{formatValue(data.totals.pipeline_estimated_value, data.totals.pipeline_currency)}</b>
        {' '}— labelled "Estimated Opportunity Value", never a confirmed budget.
      </p>
      </div>
    </>
  );
}
