export type NavPage =
  | "overview"
  | "incidents"
  | "agent-room"
  | "memory"
  | "rca"
  | "deployment-risk"
  | "learning"
  | "before-after"
  | "copilot";

export interface UserProfile {
  id: string;
  org_id: string;
  org_name: string;
  hindsight_bank_id: string;
  name: string;
  email: string;
  role: string;
}

export interface IncidentItem {
  id: string;
  org_id: string;
  incident_code: string;
  title: string;
  description: string;
  severity: "critical" | "high" | "medium" | "low";
  status: string;
  service: string;
  occurred_at: string;
  resolved_at?: string | null;
  error_messages: string[];
  log_evidence?: string | null;
  deployment_changes: string[];
  root_cause?: string | null;
  investigation_steps: string[];
  failed_fixes: string[];
  successful_resolution?: string | null;
  engineer_feedback?: string | null;
  outcome: string;
  related_incident_ids: string[];
  pattern_tags: string[];
  aliases: string[];
  data_origin: "real_public" | "synthetic_demo";
  verification_status: string;
  source_url?: string | null;
  retained_in_hindsight: boolean;
  hindsight_ref?: string | null;
  match_status: string;
  match_confidence_label?: string | null;
  no_prior_match: boolean;
  created_at: string;
  updated_at: string;
  latest_investigation_id?: string | null;
}

export interface AgentEventItem {
  id: string;
  investigation_id: string;
  from_agent: string;
  to_agent?: string | null;
  event_type: string;
  payload: Record<string, any>;
  band_event_id?: string | null;
  duration_ms?: number | null;
  created_at: string;
}

export interface RetrievedMemoryItem {
  id: string;
  investigation_id: string;
  memory_text: string;
  source_incident_code?: string | null;
  rank: number;
  score?: number | null;
  hindsight_ref?: string | null;
}

export interface RecommendationItem {
  id: string;
  investigation_id: string;
  text: string;
  supporting_evidence: string[];
  risk_flags: string[];
  requires_approval: boolean;
  engineer_decision?: string | null;
  from_memory: boolean;
}

export interface InvestigationDetail {
  id: string;
  org_id: string;
  incident_id: string;
  band_room_id?: string | null;
  status: string;
  started_at: string;
  completed_at?: string | null;
  final_diagnosis?: Record<string, any> | null;
  match_outcome?: "strong" | "partial" | "none" | null;
  confidence_score?: number | null;
  confidence_label?: string | null;
  confidence_breakdown?: Record<string, any> | null;
  matched_incident_ids: string[];
  confidence_notes?: string | null;
  agent_events: AgentEventItem[];
  retrieved_memories: RetrievedMemoryItem[];
  recommendations: RecommendationItem[];
}

export interface HealthStatus {
  status: string;
  database: { connected: boolean; error?: string | null };
  hindsight: { connected: boolean; base_url: string; version?: string | null; error?: string | null };
  band: {
    configured: boolean;
    connected: boolean;
    rest_reachable?: boolean;
    agents_online: string[];
    agents_online_count: number;
    error?: string | null;
  };
  llm: { configured: boolean; provider: string; model: string };
}

export interface PatternItem {
  id: string;
  name: string;
  description: string;
  contributing_factors: string[];
  incident_ids: string[];
  occurrence_count: number;
  last_seen_at: string;
  preventive_action?: string | null;
}

export interface CopilotTurn {
  id?: string;
  role: "user" | "assistant";
  content: string;
  cited_incidents: string[];
  answer_source?: string | null;
  recalled_count: number;
  confidence_label?: string | null;
  created_at?: string;
}
