// ---------------------------------------------------------------------------
// Single source of truth for shared labels/constants (spec §108/§109).
// The backend is authoritative for business data; only presentation labels
// and visual helpers live here.
// ---------------------------------------------------------------------------

// One shared service dictionary — never duplicate label maps in views.
export const SERVICE_LABELS: Record<string, string> = {
  software: 'Software development',
  software_development: 'Software development',
  training: 'Tech education',
  tech_education: 'Tech education',
  job_placement: 'Job placement',
  rural_digital_skills: 'Rural digital skills',
  partnership: 'Partnerships',
  advertising: 'Advertising',
  opportunity_intelligence: 'Opportunity intelligence',
  consulting: 'Consulting',
};

export function serviceLabel(key: string | null | undefined): string {
  if (!key) return '—';
  return SERVICE_LABELS[key] || key.replace(/_/g, ' ');
}

export const STAGES = [
  'DISCOVERED', 'RESEARCHING', 'QUALIFIED', 'CONTACTED',
  'ENGAGED', 'MEETING', 'PROPOSAL', 'WON', 'LOST',
];

export const PRIORITIES = ['EXTREMELY_HIGH', 'HIGH', 'MEDIUM', 'LOW', 'IGNORE'] as const;
export type Priority = (typeof PRIORITIES)[number];

export const PRIORITY_LABELS: Record<string, string> = {
  EXTREMELY_HIGH: 'P0 · Immediate',
  HIGH: 'P1 · High value',
  MEDIUM: 'P2 · Strong prospect',
  LOW: 'P3 · Nurture',
  IGNORE: 'P4 · Research only',
};

export const VERIFICATION_LABELS: Record<string, string> = {
  VERIFIED: 'Verified',
  MAIL_SERVER_VALID: 'Mail server valid',
  DOMAIN_VALID: 'Domain verified',
  FORMAT_VALID: 'Format valid',
  DISCOVERED: 'Discovered',
  UNKNOWN: 'Unverified',
  INVALID: 'Invalid',
  RISKY: 'Risky',
  BOUNCED: 'Bounced',
};

export const POSITIVE_CLASSIFICATIONS = new Set([
  'POSITIVE', 'INTERESTED', 'REQUEST_FOR_INFORMATION', 'REQUEST_FOR_PROPOSAL',
  'MEETING_REQUEST', 'PRICE_REQUEST', 'NEGOTIATION', 'REFERRAL',
]);

export function isPositiveReply(classification: string | null | undefined): boolean {
  return !!classification && POSITIVE_CLASSIFICATIONS.has(classification.toUpperCase());
}

export function stageClass(stage: string): string {
  return 'pill-st st-' + stage.toUpperCase().replace(/[^A-Z0-9_]/g, '');
}

/** Visual class for a lead score. Thresholds are presentation-only; the
 * authoritative score is backend-computed with its own config (spec §108). */
export function scoreClass(score: number): string {
  if (score >= 75) return '';
  if (score >= 60) return 'low';
  return 'ignore';
}

// ---- Navigation ---------------------------------------------------------------
export interface NavItem {
  key: string;
  label: string;
  icon: string;
  path: string;
  group: 'intelligence' | 'action' | 'system';
}

export const NAV_ITEMS: NavItem[] = [
  {key: 'overview', label: 'Overview', icon: '◉', path: '/overview', group: 'intelligence'},
  {key: 'intelligence', label: 'Intelligence', icon: '✦', path: '/intelligence', group: 'intelligence'},
  {key: 'attention', label: 'Needs attention', icon: '⚑', path: '/attention', group: 'intelligence'},
  {key: 'opportunities', label: 'Opportunities', icon: '⬡', path: '/opportunities', group: 'intelligence'},
  {key: 'grants', label: 'Grants & tenders', icon: '🏛', path: '/grants', group: 'intelligence'},
  {key: 'market', label: 'Market', icon: '📈', path: '/market', group: 'intelligence'},
  {key: 'leads', label: 'Leads', icon: '★', path: '/leads', group: 'action'},
  {key: 'organizations', label: 'Organizations', icon: '🏢', path: '/organizations', group: 'action'},
  {key: 'contacts', label: 'Contacts', icon: '👤', path: '/contacts', group: 'action'},
  {key: 'outreach', label: 'Outreach', icon: '✉', path: '/outreach', group: 'action'},
  {key: 'conversations', label: 'Conversations', icon: '💬', path: '/conversations', group: 'action'},
  {key: 'jobs', label: 'Jobs', icon: '💼', path: '/jobs', group: 'action'},
  {key: 'agent', label: 'Agent', icon: '🤖', path: '/agent', group: 'system'},
  {key: 'runs', label: 'Runs', icon: '🕐', path: '/runs', group: 'system'},
  {key: 'analytics', label: 'Analytics', icon: '📊', path: '/analytics', group: 'system'},
  {key: 'reports', label: 'Reports', icon: '📄', path: '/reports', group: 'system'},
  {key: 'suppression', label: 'Suppression', icon: '🛡', path: '/suppression', group: 'system'},
  {key: 'settings', label: 'Settings', icon: '⚙', path: '/settings', group: 'system'},
  {key: 'about', label: 'About', icon: 'ℹ', path: '/about', group: 'system'},
];

export const GROUP_LABELS: Record<NavItem['group'], string> = {
  intelligence: 'Intelligence',
  action: 'Action',
  system: 'System',
};

/** Mobile bottom-nav (spec §60): the five destinations a field user needs
 * instantly. Rendered as a fixed bottom bar on small screens. */
export const MOBILE_NAV: NavItem[] = [
  {key: 'overview', label: 'Overview', icon: '◉', path: '/overview', group: 'intelligence'},
  {key: 'opportunities', label: 'Opportunities', icon: '⬡', path: '/opportunities', group: 'intelligence'},
  {key: 'leads', label: 'Leads', icon: '★', path: '/leads', group: 'action'},
  {key: 'conversations', label: 'Conversations', icon: '💬', path: '/conversations', group: 'action'},
  {key: 'agent', label: 'Agent', icon: '🤖', path: '/agent', group: 'system'},
];
