// ---------------------------------------------------------------------------
// Shared types mirroring the FastAPI backend responses (api.py).
// Optional fields are defensive: never assume a field exists (spec §102).
// ---------------------------------------------------------------------------

export interface Health {
  status: string;
  service: string;
  time: string;
  ai_provider: string;
  ai_configured: boolean;
  ai_strong_model?: string;
  ai_cheap_model?: string;
  ai_max_tokens?: number;
  ai_top_p?: number;
  rate_limit_retry_minutes?: number;
  free_model_min_interval_seconds?: number;
  search_provider: string;
  search_configured: boolean;
  agent_search_url?: string;
  agent_search_configured?: boolean;
  agent_search_reachable?: boolean;
  email_mode: string;
  can_send_email: boolean;
  cors_origins?: string[];
}

// ---- Evidence-first intelligence (spec §7/§8/§19) --------------------------
export interface EvidenceItem {
  claim?: string;
  title?: string | null;
  url?: string | null;
  source?: string | null;
  source_type?: string | null;
  published_at?: string | null;
  fetched_at?: string | null;
  quality?: number | null;
  freshness?: number | null;
  relevance?: number | null;
}

export interface Signal {
  signal_type?: string | null;
  evidence?: string | null;
  source?: string | null;
  detected_at?: string | null;
  strength?: number | null;
  freshness?: number | null;
  confidence?: number | null;
}

// ---- Scoring (spec §21/§52) -------------------------------------------------
export interface ScoreDimension {
  score: number;
  weight: number;
  weighted: number;
}
export type ScoreBreakdown = Record<string, ScoreDimension>;

export interface TimelineEvent {
  event_type: string;
  detail: string;
  created_at: string;
}

export interface MessageInfo {
  id: number;
  direction: string;
  subject: string | null;
  status: string;
  sent_at: string | null;
}

export interface ContactInfo {
  id: number;
  full_name: string | null;
  role: string | null;
  role_type: string | null;
  email: string | null;
  phone?: string | null;
  linkedin?: string | null;
  is_primary: boolean;
  email_verified: boolean;
  verification_state?: string | null;
  verification_confidence?: number | null;
  is_opted_out?: boolean;
}

export interface Lead {
  id: number;
  title: string;
  organization_id: number;
  category: string[] | null;
  service_offer: string | null;
  stage: string;
  lead_score: number;
  confidence_score: number;
  priority: string | null;
  estimated_value: number | null;
  estimated_value_currency: string | null;
  value_estimate_note: string | null;
  opportunity_summary: string | null;
  validation_status: string | null;
  country?: string | null;
  score_breakdown?: ScoreBreakdown | null;
  confidence_report?: Record<string, unknown> | null;
  signals?: Signal[] | null;
  evidence?: EvidenceItem[] | null;
  research_depth?: number | null;
  created_at: string;
}

export interface Organization {
  id: number;
  name: string;
  website: string | null;
  domain: string | null;
  country: string | null;
  industry: string | null;
  org_type: string | null;
  description: string | null;
  source: string | null;
  is_demo: boolean;
  created_at: string;
  contacts: ContactInfo[];
}

export interface OrganizationDetail extends Organization {
  evidence?: EvidenceItem[] | null;
  leads?: Lead[];
  conversations?: Conversation[];
}

export interface LeadDetail extends Lead {
  timeline: TimelineEvent[];
  messages: MessageInfo[];
  organization: Organization | null;
}

// ---- Opportunities / jobs ----------------------------------------------------
export interface OpportunityItem {
  id: number;
  type: string;
  title: string;
  organization_name: string | null;
  country: string | null;
  deadline: string | null;
  deadline_status?: string | null;
  relevance_score: number;
  url: string | null;
  status: string;
  signals?: string[] | null;
  eligibility_score?: number | null;
  fit_score?: number | null;
}

export interface OpportunitiesResponse {
  opportunities: OpportunityItem[];
}

export interface JobItem {
  id: number;
  title: string;
  company: string | null;
  company_url?: string | null;
  country?: string | null;
  category?: string | null;
  employment_type?: string | null;
  url?: string | null;
  posted_at?: string | null;
  deadline?: string | null;
  source?: string | null;
  status: string;
}

export interface Conversation {
  id: number;
  subject: string | null;
  status: string;
  channel: string;
  lead_id: number | null;
  last_message_at: string | null;
}

export interface ConversationMessage {
  id: number;
  direction: string;
  subject: string | null;
  body: string | null;
  status: string;
  created_at: string | null;
  sent_at: string | null;
}

export interface ConversationResponse {
  id: number;
  classification: string;
  confidence: number;
  raw_text: string;
  action_taken: string | null;
  created_at: string;
}

export interface ConversationDetail extends Conversation {
  lead_title?: string | null;
  lead?: Lead | null;
  responses: ConversationResponse[];
  messages: ConversationMessage[];
}

// ---- Agent runs / jobs (spec §42/§43) ----------------------------------------
export interface AgentRun {
  id: number;
  agent_name: string;
  trigger: string;
  status: string;
  items_processed: number;
  started_at: string;
  finished_at: string | null;
  error: string | null;
  stage?: string | null;
  job_id?: number | null;
  parent_run_id?: number | null;
  retry_count?: number;
  duration_seconds?: number | null;
}

export interface RunOutput {
  id: number;
  entity_type: string;
  entity_id: number;
  action: string;
}

export interface AgentRunDetail extends AgentRun {
  metrics: Record<string, unknown> | null;
  outputs: RunOutput[];
}

export interface JobStatus {
  id: number;
  job_type: string;
  status: string;
  attempts: number;
  max_attempts: number;
  result: Record<string, unknown> | null;
  error: string | null;
  claimant: string | null;
  created_at: string | null;
  started_at: string | null;
  finished_at: string | null;
}

export interface JobRow {
  id: number;
  job_type: string;
  status: string;
  attempts: number;
  max_attempts: number;
  error: string | null;
  claimant: string | null;
  created_at: string | null;
  started_at: string | null;
  finished_at: string | null;
}

// ---- Contacts / messages (spec §30/§31) --------------------------------------
export interface ContactRow {
  id: number;
  full_name: string | null;
  role: string | null;
  role_type: string | null;
  email: string | null;
  phone?: string | null;
  linkedin?: string | null;
  verification_state: string | null;
  verification_confidence: number | null;
  email_verified: boolean;
  is_primary: boolean;
  is_opted_out: boolean;
  organization: {id: number; name: string; domain?: string | null; country?: string | null};
}

export interface MessageItem {
  id: number;
  lead_id: number | null;
  contact_id: number | null;
  campaign_id: number | null;
  channel: string;
  direction: string;
  subject: string | null;
  status: string;
  error: string | null;
  created_at: string | null;
  sent_at: string | null;
  lead_title: string | null;
  contact_email: string | null;
  contact_name: string | null;
}

// ---- Activity / realtime (spec §8) -------------------------------------------
export interface ActivityRun {
  id: number;
  agent_name: string;
  trigger: string;
  status: string;
  stage?: string | null;
  items_processed: number;
  started_at: string;
  finished_at: string | null;
  error: string | null;
}

export interface ActivityResponse {
  id: number;
  lead_id: number | null;
  conversation_id: number | null;
  classification: string;
  confidence: number;
  raw_text: string;
  created_at: string;
}

export interface ActivityResponseBundle {
  runs: ActivityRun[];
  responses: ActivityResponse[];
}

// ---- Dashboard payloads --------------------------------------------------------
export interface OverviewToday {
  new_organizations: number;
  new_leads: number;
  outreach_sent_today: number;
  replies_today: number;
}

export interface OverviewTotals {
  total_leads: number;
  new_today: number;
  qualified: number;
  outreach_sent: number;
  replies: number;
  positive_replies: number;
  engaged: number;
  meetings: number;
  won: number;
  pipeline_estimated_value: number;
  pipeline_currency: string;
  pipeline_by_currency?: Record<string, number>;
}

export interface RepliesByDay {
  date: string;
  replies: number;
}

export interface Overview {
  today: OverviewToday;
  totals: OverviewTotals;
  pipeline: Record<string, number>;
  by_area: Record<string, number>;
  replies_by_day: RepliesByDay[];
}

export interface OpportunityDashboard {
  opportunities: Record<string, number>;
  jobs_by_category: Record<string, number>;
}

export interface DailyReport {
  generated_at: string;
  research_completed: number;
  new_qualified_opportunities: number;
  high_priority: Record<string, number>;
  outreach_sent_today: number;
  replies_today: number;
  positive_replies_today: number;
  meetings_today: number;
  most_promising_opportunity: {
    organization: string;
    score: number;
    service: string | null;
    why: string;
    breakdown?: ScoreBreakdown | null;
  } | null;
  top_market: string | null;
  top_signal: string | null;
}

export interface SuppressionEntry {
  kind: string;
  value: string;
  reason: string;
  source: string;
}

export interface RunResult {
  status: string;
  result: Record<string, unknown>;
}

// ---- Pagination (spec §25/§66) -----------------------------------------------
export interface Paged<T> {
  items: T[];
  total: number;
}
