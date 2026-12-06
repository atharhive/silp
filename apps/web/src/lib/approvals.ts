import type { Evidence } from "@/design";
import { inr } from "@/lib/format";
import type { Approval, Job } from "./types";

/** The draft step an approval is about: the done step the approved task depends on. */
export function evidenceFor(job: Job, approval: Approval): Evidence | undefined {
  const task = job.tasks.find((t) => t.id === approval.task_id);
  const draft = (task?.deps ?? [])
    .map((id) => job.tasks.find((t) => t.id === id))
    .find((t) => t?.status === "done" && t.envelope);
  const env = draft?.envelope;
  if (!env) return undefined;
  const vendor = (env.data["vendor"] as { name?: string } | undefined)?.name;
  const amount = env.data["amount_inr"];
  const headline =
    vendor && typeof amount === "number"
      ? `${vendor}: ${inr(amount)}`
      : vendor
        ? `Vendor: ${vendor}`
        : undefined;
  return {
    headline,
    claims: env.claims,
    citations: env.citations,
    confidence: env.confidence,
    breakdown: env.confidence_breakdown,
    warnings: env.warnings,
  };
}

/** A later step waits until every earlier step on the same task has been approved. */
export function isWaiting(job: Job | undefined, approval: Approval): boolean {
  return (
    !!job &&
    job.approvals.some(
      (a) => a.task_id === approval.task_id && a.status === "pending" && a.step_index < approval.step_index,
    )
  );
}

export const stepCount = (job: Job | undefined, approval: Approval): number | undefined =>
  job ? job.approvals.filter((a) => a.task_id === approval.task_id).length : undefined;
