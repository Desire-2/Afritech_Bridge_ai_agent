import {describe, expect, it} from 'vitest';
import {formatCurrency, formatDateTime, deadlineInfo} from '../utils/format';
import {isPositiveReply, scoreClass, serviceLabel} from '../utils/config';

describe('format helpers', () => {
  it('formats currency with the given currency (never assumes RWF)', () => {
    expect(formatCurrency(1200, 'USD')).toBe('$1,200');
    const rwf = formatCurrency(1200, 'RWF');
    expect(rwf).toContain('RWF');
    expect(rwf).toContain('1,200');
    expect(formatCurrency(1200, 'KES')).toContain('KES');
    expect(formatCurrency(null, 'USD')).toBe('—');
  });

  it('renders dates in the Africa/Kigali business timezone', () => {
    // 2026-08-09T12:00:00Z = 14:00 in Kigali (UTC+2)
    const out = formatDateTime('2026-08-09T12:00:00.000Z');
    expect(out).toContain('14:00');
    expect(out).toContain('2026');
  });

  it('deadlineInfo classifies critical/urgent/expired windows', () => {
    const in2days = new Date(Date.now() + 2 * 86_400_000).toISOString();
    expect(deadlineInfo(in2days).kind).toBe('CRITICAL');
    const in6days = new Date(Date.now() + 6 * 86_400_000).toISOString();
    expect(deadlineInfo(in6days).kind).toBe('URGENT');
    const in10days = new Date(Date.now() + 10 * 86_400_000).toISOString();
    expect(deadlineInfo(in10days).kind).toBe('ACTIVE');
    const past = new Date(Date.now() - 86_400_000).toISOString();
    expect(deadlineInfo(past).kind).toBe('EXPIRED');
    expect(deadlineInfo(null).kind).toBe('UNKNOWN');
  });
});

describe('config helpers', () => {
  it('serviceLabel has a single shared mapping', () => {
    expect(serviceLabel('software')).toBe('Software development');
    expect(serviceLabel('rural_digital_skills')).toBe('Rural digital skills');
    expect(serviceLabel(null)).toBe('—');
  });

  it('recognizes positive reply classifications', () => {
    expect(isPositiveReply('MEETING_REQUEST')).toBe(true);
    expect(isPositiveReply('POSITIVE')).toBe(true);
    expect(isPositiveReply('NOT_INTERESTED')).toBe(false);
    expect(isPositiveReply(null)).toBe(false);
  });

  it('scoreClass is presentational only', () => {
    expect(scoreClass(90)).toBe('');
    expect(scoreClass(65)).toBe('low');
    expect(scoreClass(30)).toBe('ignore');
  });
});
