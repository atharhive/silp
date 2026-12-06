import { plain } from "./format";
import type { Job, SilpEvent, Task } from "./types";

export interface Placed {
  task: Task;
  x: number;
  y: number;
  level: number;
}

export const NODE_W = 216;
export const NODE_H = 72;
const GAP_X = 40;
const GAP_Y = 28;

/**
 * Lay the plan out left to right: a task sits one column after its latest dependency, and tasks
 * in a column keep the order the planner gave them. Unknown dependencies are ignored.
 */
export function layoutDag(tasks: Task[]): Placed[] {
  const byId = new Map(tasks.map((t) => [t.id, t]));
  const level = new Map<string, number>();
  const visiting = new Set<string>();
  const depth = (t: Task): number => {
    const known = level.get(t.id);
    if (known !== undefined) return known;
    if (visiting.has(t.id)) return 0; // a cycle cannot be laid out; the executor rejects it anyway
    visiting.add(t.id);
    const parents = t.deps.map((d) => byId.get(d)).filter((p): p is Task => p !== undefined);
    const value = parents.length ? Math.max(...parents.map(depth)) + 1 : 0;
    visiting.delete(t.id);
    level.set(t.id, value);
    return value;
  };
  const rows = new Map<number, number>();
  return tasks.map((task) => {
    const l = depth(task);
    const row = rows.get(l) ?? 0;
    rows.set(l, row + 1);
    return { task, level: l, x: l * (NODE_W + GAP_X), y: row * (NODE_H + GAP_Y) };
  });
}

export interface Edge {
  id: string;
  source: string;
  target: string;
  /** The target is running, so the line carries work. */
  active: boolean;
}

export function dagEdges(tasks: Task[]): Edge[] {
  const ids = new Set(tasks.map((t) => t.id));
  return tasks.flatMap((t) =>
    t.deps
      .filter((d) => ids.has(d))
      .map((d) => ({ id: `${d}->${t.id}`, source: d, target: t.id, active: t.status === "running" })),
  );
}

export interface Now {
  tone: "live" | "warning" | "success" | "danger" | "neutral";
  headline: string;
  detail?: string;
}

/** What the agent is doing right now, in a sentence, from the job and its latest events. */
export function describeNow(job: Job, events: SilpEvent[]): Now {
  const running = job.tasks.filter((t) => t.status === "running");
  const first = running[0];
  if (first) {
    const started = [...events].reverse().find((e) => e.type === "skill_started" && e.task_id === first.id);
    const attempt = typeof started?.payload["attempt"] === "number" ? started.payload["attempt"] : first.attempts;
    return {
      tone: "live",
      headline: `Running ${first.skill}`,
      detail: `${first.description}${attempt > 1 ? ` (attempt ${attempt})` : ""}${running.length > 1 ? ` · ${running.length - 1} more in parallel` : ""}`,
    };
  }
  const waiting = job.approvals.filter((a) => a.status === "pending");
  const next = waiting.sort((a, b) => a.step_index - b.step_index)[0];
  if (job.status === "awaiting_approval" || next) {
    return {
      tone: "warning",
      headline: next ? `Waiting for ${plain(next.required_role)} to approve ${plain(next.action)}` : "Waiting for an approval",
    };
  }
  const handoff = [...events].reverse().find((e) => e.type === "handoff_requested");
  if (job.status === "needs_human") {
    return { tone: "warning", headline: "Waiting for a person", detail: String(handoff?.payload["question"] ?? "") || undefined };
  }
  if (job.status === "plan_review") return { tone: "warning", headline: "Waiting for you to confirm the plan" };
  if (job.status === "done") return { tone: "success", headline: "Finished" };
  if (job.status === "failed") return { tone: "danger", headline: "Stopped after a failure" };
  if (job.status === "paused") return { tone: "neutral", headline: "Paused" };
  if (job.status === "cancelled") return { tone: "neutral", headline: "Cancelled" };
  const ready = job.tasks.find((t) => t.status === "ready" || t.status === "pending");
  return { tone: "neutral", headline: ready ? `Next: ${ready.skill}` : "Idle" };
}

export interface EventFilter {
  type: string;
  actor: string;
}

export function filterEvents(events: SilpEvent[], f: EventFilter): SilpEvent[] {
  return events.filter((e) => (!f.type || e.type === f.type) && (!f.actor || e.actor === f.actor));
}

export const distinct = (values: string[]): string[] => [...new Set(values)].sort();
