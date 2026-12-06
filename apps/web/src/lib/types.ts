/** Shapes returned by the Silp REST API (see docs/interfaces.md). */

export type Role = "admin" | "project_manager" | "site_engineer" | "finance" | "viewer" | "service";

export interface Me {
  user_id: string;
  role: Role;
  name: string;
}

export interface Project {
  id: string;
  name: string;
  location: string;
}

export interface Citation {
  id: string;
  kind: string;
  ref: string;
  url?: string | null;
  snippet: string;
  retrieved_at: string;
}

export interface Claim {
  id: string;
  path: string;
  text: string;
  citation_ids: string[];
}

export interface ConfidenceBreakdown {
  source_coverage: number;
  grounding: number;
  self_consistency: number;
  parse_quality: number;
}

export interface Envelope {
  skill: string;
  skill_version: string;
  status: "ok" | "needs_human" | "error";
  data: Record<string, unknown>;
  claims: Claim[];
  citations: Citation[];
  confidence: number;
  confidence_breakdown: ConfidenceBreakdown;
  handoff?: { question: string; options: string[] } | null;
  warnings: string[];
  usage?: { model: string; cost_inr: number; latency_ms: number };
}

export interface Task {
  id: string;
  skill: string;
  type: string;
  description: string;
  status: string;
  deps: string[];
  attempts: number;
  envelope: Envelope | null;
}

export interface Approval {
  id: string;
  job_id: string;
  task_id: string;
  action: string;
  required_role: Role;
  amount_inr: number | null;
  status: string;
  step_index: number;
  decided_by: string | null;
  amount_limited: boolean;
  can_decide?: boolean;
  project_id?: string | null;
}

export interface JobSummary {
  id: string;
  project_id: string;
  status: string;
  text: string;
  channel: string;
  created_at: string;
  tasks_done: number;
  tasks_total: number;
}

export interface Job extends Omit<JobSummary, "created_at" | "tasks_done" | "tasks_total"> {
  requester_id: string;
  plan_version: number;
  tasks: Task[];
  approvals: Approval[];
}

export interface SilpEvent {
  seq: number;
  id: string;
  type: string;
  actor: string;
  job_id: string | null;
  task_id: string | null;
  ts: string;
  payload: Record<string, unknown>;
  project_id?: string | null;
}

export interface Alert {
  seq: number;
  ts: string;
  job_id: string | null;
  project_id?: string | null;
  severity: "attention" | "warning" | "danger";
  title: string;
}

export interface Overview {
  now: string;
  active_jobs: JobSummary[];
  jobs_total: number;
  approvals_mine: Approval[];
  spend_today_inr: number;
  alerts: Alert[];
}

export interface SilpDocument {
  id: string;
  project_id: string;
  filename: string;
  kind: string;
  sha256: string;
  uploaded_by: string;
  created_at: string;
  version: number;
}

export interface Preview {
  filename: string;
  kind: "table" | "pdf" | "none";
  columns?: string[];
  rows?: (string | number | null)[][];
  total_rows?: number;
  truncated?: boolean;
  note?: string;
}

export interface BidVendor {
  id: string;
  name: string;
  total_inr: number | null;
  lead_time_days: number | null;
  gaps: string[];
  rank: number | null;
  complete: boolean;
  reasons: string[];
}

export interface Bids {
  job_id: string;
  task_id: string;
  status: string;
  confidence: number;
  recommendation: { vendor_id: string; rationale: string; confidence: number } | null;
  basis: string | null;
  vendors: BidVendor[];
  lines: { line_id: string; description?: string; quantity?: number; unit?: string }[];
  rows: {
    line_id: string;
    per_vendor: Record<
      string,
      { landed_unit_cost: number | null; landed_total: number | null; gaps: string[] }
    >;
  }[];
  claims: Claim[];
  citations: Citation[];
  warnings: string[];
  artifact_id: string | null;
}

export interface User {
  id: string;
  name: string;
  email: string | null;
  role: Role;
  is_active: boolean;
  telegram_linked: boolean;
  active_keys: number;
}

export interface Policy {
  limits_inr: { project_manager: number; finance: number };
  escalation_hours: number;
  first_time_vendor_role: Role;
  always_human: string[];
  rules: Record<string, unknown>[];
  load_error: string | null;
  can_edit: boolean;
}

export interface Costs {
  total_usd: number;
  total_inr: number;
  calls: number;
  failed_calls: number;
  by_model: { model: string; calls: number; cost_usd: number; cost_inr: number; tokens: number }[];
  by_provider: { provider: string; mode: "cloud" | "offline"; calls: number; cost_inr: number }[];
  by_job: { key: string; cost_inr: number }[];
  by_skill: { key: string; cost_inr: number }[];
  by_day: { day: string; cost_inr: number }[];
  latency_ms: {
    p50: number | null;
    p95: number | null;
    by_model: { model: string; p50: number | null; p95: number | null; calls: number }[];
  };
}

export interface Clock {
  sim_mode: boolean;
  now: string;
  speed: number;
}

export interface Invention {
  id: string;
  name: string;
  version: string;
  status: "pending_approval" | "active" | "rejected" | "rejected_by_scan" | "tests_failed";
  description: string;
  created_at: string;
  approved_by: string | null;
  decided_at: string | null;
  decision_reason: string | null;
  sandbox_level: "container" | "reduced" | null;
  scan: { severity: string; rule: string; line: number; message: string }[];
  tests: {
    ok: boolean;
    output: { total: number; passed: number; failed: { test: string; error: string }[] } | null;
    detail: string;
    duration_ms: number;
    timed_out: boolean;
  } | null;
  risk_notes: string[];
  uses: number;
  files?: Record<string, string>;
}
