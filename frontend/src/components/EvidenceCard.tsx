// ---------------------------------------------------------------------------
// Evidence panel + signal badges + FACT/INFERENCE/HYPOTHESIS reasoning
// (spec §7/§16/§19/§20/§84). Everything renders real backend fields.
// ---------------------------------------------------------------------------

import {EvidenceItem, Signal} from '../types';
import {formatDate, pct} from '../utils/format';
import {Chip, FactBadge} from './ui';

export const SIGNAL_LABELS: Record<string, {label: string; tone: 'g' | 'o' | 'r' | 'b' | ''}> = {
  FUNDING_SIGNAL: {label: 'Funding', tone: 'g'},
  GRANT_SIGNAL: {label: 'Grant', tone: 'g'},
  HIRING_SIGNAL: {label: 'Hiring', tone: 'o'},
  TRAINING_SIGNAL: {label: 'Training need', tone: 'b'},
  DIGITAL_SKILLS_EXPANSION: {label: 'Digital skills expansion', tone: 'b'},
  DIGITAL_TRANSFORMATION: {label: 'Digital transformation', tone: 'b'},
  TECHNOLOGY_PROCUREMENT: {label: 'Technology procurement', tone: 'o'},
  WEBSITE_SOFTWARE_NEED: {label: 'Website / software need', tone: 'o'},
  WORKFORCE_DEVELOPMENT: {label: 'Workforce development', tone: 'b'},
  RURAL_DEVELOPMENT: {label: 'Rural development', tone: 'g'},
  EXPANSION_SIGNAL: {label: 'Expansion', tone: 'b'},
  PARTNERSHIP_SIGNAL: {label: 'Partnership', tone: 'g'},
  TENDER_SIGNAL: {label: 'Tender', tone: 'o'},
  ADVERTISING_SIGNAL: {label: 'Advertising', tone: ''},
  LEADERSHIP_CHANGE: {label: 'Leadership change', tone: 'o'},
  NEW_PROJECT: {label: 'New project', tone: 'g'},
  GENERAL: {label: 'Signal', tone: ''},
};

export function signalInfo(type: string | null | undefined) {
  const key = (type || '').toUpperCase();
  const known = SIGNAL_LABELS[key];
  if (known) return {label: known.label, tone: known.tone, key};
  return {label: key ? key.replace(/_/g, ' ').toLowerCase() : 'Signal', tone: '' as const, key};
}

export function SignalBadge({signal}: {signal: Signal | string}) {
  const type = typeof signal === 'string' ? signal : signal.signal_type || null;
  const {label, tone} = signalInfo(type);
  return <Chip tone={tone}>{label}</Chip>;
}

/** One evidence source row (spec §19). */
export function EvidenceRow({ev}: {ev: EvidenceItem}) {
  const quality = typeof ev.quality === 'number' ? ev.quality : null;
  const published = ev.published_at || ev.fetched_at;
  return (
    <div className="evidence-row">
      <div className="evidence-top">
        <FactBadge claimType={(ev as EvidenceItem & {claim_type?: string}).claim_type} />
        <span className="small">{ev.source || ev.title || 'Web source'}</span>
        {quality !== null && (
          <span className={`small ${quality >= 0.8 ? 'ok' : quality >= 0.5 ? '' : 'muted'}`}>
            source quality {pct(quality)}
          </span>
        )}
      </div>
      {ev.claim && <div className="small" style={{marginTop: 4}}>{ev.claim}</div>}
      <div className="evidence-meta">
        {published && <span className="small muted">Published {formatDate(published)}</span>}
        {ev.source_type && <span className="small muted">{ev.source_type}</span>}
        {ev.url && (
          <a className="link small" href={ev.url} target="_blank" rel="noopener noreferrer">source ↗</a>
        )}
      </div>
    </div>
  );
}

export function EvidenceCard({evidence}: {evidence?: EvidenceItem[] | null}) {
  if (!evidence || evidence.length === 0) return null;
  return (
    <div>
      <div className="section-title">Evidence</div>
      <div className="evidence-list">
        {evidence.map((ev, i) => (
          <EvidenceRow key={i} ev={ev} />
        ))}
      </div>
    </div>
  );
}

/** Signal list with detected time + confidence (spec §16/§17). */
export function SignalList({signals}: {signals?: Signal[] | null}) {
  if (!signals || signals.length === 0) return null;
  return (
    <div>
      <div className="section-title">Signals detected</div>
      <div className="signal-list">
        {signals.map((s, i) => (
          <div className="signal-item" key={i}>
            <div className="row-flex">
              <SignalBadge signal={s} />
              {typeof s.confidence === 'number' && (
                <span className="small muted">confidence {pct(s.confidence)}</span>
              )}
              {s.detected_at && <span className="small muted">{formatDate(s.detected_at)}</span>}
            </div>
            {s.evidence && <div className="small" style={{marginTop: 4}}>{s.evidence}</div>}
            {s.source && <div className="small muted" style={{marginTop: 2}}>{s.source}</div>}
          </div>
        ))}
      </div>
    </div>
  );
}

/** FACT / INFERENCE / HYPOTHESIS reasoning block (spec §20/§83).
 * Facts come from evidence records; inferences from detected signals; the
 * opportunity hypothesis is the lead's own summary — never hidden CoT. */
export function ReasoningBlock({evidence, signals, hypothesis, hypothesisNote}: {
  evidence?: EvidenceItem[] | null;
  signals?: Signal[] | null;
  hypothesis?: string | null;
  hypothesisNote?: string | null;
}) {
  const facts = evidence ?? [];
  return (
    <div className="reasoning">
      {facts.length > 0 && (
        <div className="reasoning-group">
          <div className="row-flex">
            <FactBadge claimType="FACT" />
            <span className="small muted">{facts.length} evidence source{facts.length === 1 ? '' : 's'}</span>
          </div>
          {facts.slice(0, 3).map((ev, i) => (
            <div key={i} className="small" style={{margin: '2px 0'}}>· {ev.claim}</div>
          ))}
        </div>
      )}
      {signals && signals.length > 0 && (
        <div className="reasoning-group">
          <div className="row-flex">
            <FactBadge claimType="INFERENCE" />
            <span className="small muted">signals derived from the evidence above</span>
          </div>
          {signals.slice(0, 3).map((s, i) => (
            <div key={i} className="small" style={{margin: '2px 0'}}>· {s.evidence}</div>
          ))}
        </div>
      )}
      {hypothesis && (
        <div className="reasoning-group">
          <div className="row-flex">
            <FactBadge claimType="HYPOTHESIS" />
            <span className="small muted">{hypothesisNote || 'opportunity hypothesis to be validated by outreach'}</span>
          </div>
          <div className="small" style={{margin: '2px 0'}}>· {hypothesis}</div>
        </div>
      )}
    </div>
  );
}
