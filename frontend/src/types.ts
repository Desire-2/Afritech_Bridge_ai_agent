// ---------------------------------------------------------------------------
// Shared types mirroring the FastAPI backend responses (api.py)
// ---------------------------------------------------------------------------

export interface Health {
  status: string;
  service: string;
  time: string;
  ai_provider: string;
  ai_configured: boolean;
  search_provider: string;
  search_configured: boolean;
  email_mode: string;
  can_send_email: boolean;
}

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
}

export interface RepliesByDay {
  date: string; // YYYY-MM-DD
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
  created_at: string;
}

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
  is_primary: boolean;
  email_verified: boolean;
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

export interface LeadDetail extends Lead {
  timeline: TimelineEvent[];
  messages: MessageInfo[];
  organization: Organization | null;
}

export interface OpportunityItem {
  id: number;
  type: string;
  title: string;
  organization_name: string | null;
  country: string | null;
  deadline: string | null;
  relevance_score: number;
  url: string | null;
  status: string;
}

export interface OpportunitiesResponse {
  opportunities: OpportunityItem[];
}

export interface Conversation {
  id: number;
  subject: string | null;
  status: string;
  channel: string;
  lead_id: number | null;
  last_message_at: string | null;
}

export interface AgentRun {
  id: number;
  agent_name: string;
  trigger: string;
  status: string;
  items_processed: number;
  started_at: string;
  finished_at: string | null;
  error: string | null;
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
