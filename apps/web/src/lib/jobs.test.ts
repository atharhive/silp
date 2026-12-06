import { describe, expect, it } from "vitest";
import { dagEdges, describeNow, distinct, filterEvents, layoutDag, NODE_H, NODE_W } from "./jobs";
import type { Job, SilpEvent, Task } from "./types";

const task = (id: string, deps: string[] = [], status = "pending", extra: Partial<Task> = {}): Task => ({
  id, skill: `skill_${id}`, type: "custom_skill", description: `do ${id}`, status, deps, attempts: 0, envelope: null, ...extra,
});
const job = (tasks: Task[], extra: Partial<Job> = {}): Job => ({
  id: "j", project_id: "p", status: "running", text: "x", channel: "web", requester_id: "u", plan_version: 1, tasks, approvals: [], ...extra,
});
const ev = (type: string, payload: Record<string, unknown> = {}, extra: Partial<SilpEvent> = {}): SilpEvent => ({
  seq: 1, id: "e", type, actor: "svc", job_id: "j", task_id: null, ts: "2026-12-06T10:00:00Z", payload, ...extra,
});

describe("layoutDag", () => {
  it("puts each task one column after its latest dependency", () => {
    const placed = layoutDag([task("a"), task("b"), task("c", ["a", "b"]), task("d", ["c"])]);
    expect(placed.map((p) => [p.task.id, p.level])).toEqual([["a", 0], ["b", 0], ["c", 1], ["d", 2]]);
  });
  it("stacks a column in the planner's order without overlap", () => {
    const [a, b] = layoutDag([task("a"), task("b")]);
    expect(a!.x).toBe(b!.x);
    expect(b!.y - a!.y).toBeGreaterThanOrEqual(NODE_H);
  });
  it("moves right by at least a node's width per level", () => {
    const [a, b] = layoutDag([task("a"), task("b", ["a"])]);
    expect(b!.x - a!.x).toBeGreaterThanOrEqual(NODE_W);
  });
  it("ignores unknown dependencies and survives a cycle", () => {
    expect(layoutDag([task("a", ["ghost"])])[0]!.level).toBe(0);
    expect(() => layoutDag([task("a", ["b"]), task("b", ["a"])])).not.toThrow();
  });
});

describe("dagEdges", () => {
  it("draws one edge per known dependency and marks work in flight", () => {
    const edges = dagEdges([task("a", [], "done"), task("b", ["a", "ghost"], "running")]);
    expect(edges).toEqual([{ id: "a->b", source: "a", target: "b", active: true }]);
  });
});

describe("describeNow", () => {
  it("names the running step and its attempt", () => {
    const j = job([task("a", [], "running", { attempts: 2 })]);
    const now = describeNow(j, [ev("skill_started", { attempt: 2 }, { task_id: "a" })]);
    expect(now).toMatchObject({ tone: "live", headline: "Running skill_a", detail: "do a (attempt 2)" });
  });
  it("mentions steps running in parallel", () => {
    const now = describeNow(job([task("a", [], "running"), task("b", [], "running")]), []);
    expect(now.detail).toContain("1 more in parallel");
  });
  it("says who must approve next", () => {
    const j = job([task("a", [], "done")], {
      status: "awaiting_approval",
      approvals: [
        { id: "2", job_id: "j", task_id: "a", action: "issue_po", required_role: "finance", amount_inr: 1, status: "pending", step_index: 1, decided_by: null, amount_limited: true },
        { id: "1", job_id: "j", task_id: "a", action: "issue_po", required_role: "project_manager", amount_inr: 1, status: "pending", step_index: 0, decided_by: null, amount_limited: false },
      ],
    });
    expect(describeNow(j, []).headline).toBe("Waiting for project manager to approve issue PO");
  });
  it("shows the question a person has to answer", () => {
    const now = describeNow(job([], { status: "needs_human" }), [ev("handoff_requested", { question: "Which brand?" })]);
    expect(now).toMatchObject({ tone: "warning", headline: "Waiting for a person", detail: "Which brand?" });
  });
  it.each([
    ["done", "success", "Finished"],
    ["failed", "danger", "Stopped after a failure"],
    ["paused", "neutral", "Paused"],
    ["plan_review", "warning", "Waiting for you to confirm the plan"],
  ])("handles a %s job", (status, tone, headline) => {
    expect(describeNow(job([], { status }), [])).toMatchObject({ tone, headline });
  });
});

describe("event filters", () => {
  const events = [ev("job_created", {}, { actor: "u1" }), ev("skill_started", {}, { actor: "svc" }), ev("skill_started", {}, { actor: "u1" })];
  it("filters by type and actor", () => {
    expect(filterEvents(events, { type: "skill_started", actor: "" })).toHaveLength(2);
    expect(filterEvents(events, { type: "skill_started", actor: "u1" })).toHaveLength(1);
    expect(filterEvents(events, { type: "", actor: "" })).toHaveLength(3);
  });
  it("lists distinct values sorted", () => {
    expect(distinct(["b", "a", "b"])).toEqual(["a", "b"]);
  });
});
