import { QueryClient } from "@tanstack/react-query";
import { describe, expect, it, vi } from "vitest";
import { invalidateFor, staleKeys } from "./live";
import type { SilpEvent } from "./types";

const ev = (type: string, job_id: string | null = "j1"): SilpEvent => ({
  seq: 1, id: "e", type, actor: "svc", job_id, task_id: null, ts: "2026-12-06T10:00:00Z", payload: {},
});
const has = (keys: unknown[][], key: unknown[]) => keys.some((k) => JSON.stringify(k) === JSON.stringify(key));

describe("which screens an event refreshes", () => {
  it("refreshes the job, its events and the lists when a step changes", () => {
    const keys = staleKeys(ev("task_status_changed"));
    for (const k of [["job", "j1"], ["events", "j1"], ["jobs"], ["approvals"], ["overview"], ["audit"]]) expect(has(keys, k)).toBe(true);
  });
  it("refreshes costs when a skill finishes, the user list when one is added, and the policy when it is edited", () => {
    expect(has(staleKeys(ev("skill_finished")), ["costs"])).toBe(true);
    expect(has(staleKeys(ev("user_created", null)), ["admin", "users"])).toBe(true);
    expect(has(staleKeys(ev("policy_updated", null)), ["admin", "policy"])).toBe(true);
  });
  it("refreshes documents on upload and nothing job-specific without a job", () => {
    expect(has(staleKeys(ev("document_uploaded", null)), ["documents"])).toBe(true);
    expect(staleKeys(ev("job_created", null)).some((k) => k[0] === "job")).toBe(false);
  });
  it("refreshes each key once however many events arrive", () => {
    const queries = new QueryClient();
    const spy = vi.spyOn(queries, "invalidateQueries");
    invalidateFor(queries, [ev("task_status_changed"), ev("task_status_changed"), ev("skill_started")]);
    const keys = spy.mock.calls.map((c) => JSON.stringify(c[0]?.queryKey));
    expect(new Set(keys).size).toBe(keys.length);
  });
});
