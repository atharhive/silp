/** One vocabulary for job, task and approval states: a tone and a plain label. */
export type Tone = "neutral" | "success" | "warning" | "danger" | "info" | "live";

interface StatusSpec {
  tone: Tone;
  label: string;
}

const SPECS: Record<string, StatusSpec> = {
  // jobs and tasks
  created: { tone: "neutral", label: "Created" },
  planning: { tone: "info", label: "Planning" },
  plan_review: { tone: "warning", label: "Plan review" },
  pending: { tone: "neutral", label: "Pending" },
  ready: { tone: "info", label: "Ready" },
  running: { tone: "live", label: "Running" },
  paused: { tone: "neutral", label: "Paused" },
  awaiting_approval: { tone: "warning", label: "Awaiting approval" },
  needs_human: { tone: "warning", label: "Needs a person" },
  done: { tone: "success", label: "Done" },
  failed: { tone: "danger", label: "Failed" },
  cancelled: { tone: "neutral", label: "Cancelled" },
  skipped: { tone: "neutral", label: "Skipped" },
  blocked: { tone: "neutral", label: "Blocked" },
  // approvals
  approved: { tone: "success", label: "Approved" },
  rejected: { tone: "danger", label: "Rejected" },
  escalated: { tone: "warning", label: "Escalated" },
  // invented skills
  pending_approval: { tone: "warning", label: "Waiting for an admin" },
  active: { tone: "success", label: "Active" },
  rejected_by_scan: { tone: "danger", label: "Refused by the safety scan" },
  tests_failed: { tone: "danger", label: "Tests failed" },
  // trust
  ok: { tone: "success", label: "OK" },
  error: { tone: "danger", label: "Error" },
};

export function statusSpec(status: string): StatusSpec {
  return SPECS[status] ?? { tone: "neutral", label: status.replace(/_/g, " ") };
}

export const TONE_DOT: Record<Tone, string> = {
  neutral: "bg-fg-3",
  success: "bg-success",
  warning: "bg-warning",
  danger: "bg-danger",
  info: "bg-info",
  live: "bg-accent",
};

export const TONE_TEXT: Record<Tone, string> = {
  neutral: "text-fg-2",
  success: "text-success",
  warning: "text-warning",
  danger: "text-danger",
  info: "text-info",
  live: "text-accent-text",
};

export const TONE_SOFT: Record<Tone, string> = {
  neutral: "bg-surface-2 text-fg-2",
  success: "bg-success-soft text-success",
  warning: "bg-warning-soft text-warning",
  danger: "bg-danger-soft text-danger",
  info: "bg-info-soft text-info",
  live: "bg-accent-soft text-accent-text",
};
