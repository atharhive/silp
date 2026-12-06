import { screen, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { afterEach, describe, expect, it, vi } from "vitest";
import { App } from "@/App";
import type { Approval, Envelope, Job } from "@/lib/types";
import { mockApi, problem, renderApp } from "@/test-utils";

afterEach(() => {
  vi.restoreAllMocks();
  sessionStorage.clear();
  localStorage.clear();
});

const quiet = () => new Response(new ReadableStream({ start() {} }), { status: 200 });
const JOB = "01JOB0000000000000000AAAAA";

const draft: Envelope = {
  skill: "draft_po",
  skill_version: "1.0.0",
  status: "ok",
  data: { vendor: { vendor_id: "v1", name: "City Building Supply" }, amount_inr: 3142146 },
  claims: [{ id: "k1", path: "$.amount_inr", text: "Landed total is ₹31,42,146", citation_ids: ["c1"] }],
  citations: [{ id: "c1", kind: "calculation", ref: "landed_cost/v1/L1", snippet: "(52000 per mt) x 40 + GST 18%", retrieved_at: "2026-12-06T10:00:00Z" }],
  confidence: 0.91,
  confidence_breakdown: { source_coverage: 1, grounding: 1, self_consistency: 0.9, parse_quality: 0.9 },
  warnings: ["First order with this vendor"],
};
const approval = (n: number, role: Approval["required_role"], extra: Partial<Approval> = {}): Approval => ({
  id: `a${n}`, job_id: JOB, task_id: "t-po", action: "issue_po", required_role: role, amount_inr: 3142146,
  status: "pending", step_index: n, decided_by: null, amount_limited: n === 1, can_decide: true, ...extra,
});
const job: Job = {
  id: JOB, project_id: "p1", status: "awaiting_approval", text: "Order TMT bars for Block A", channel: "web",
  requester_id: "u1", plan_version: 1,
  tasks: [
    { id: "t-draft", skill: "draft_po", type: "create_po", description: "Draft the PO", status: "done", deps: [], attempts: 1, envelope: draft },
    { id: "t-po", skill: "issue_po", type: "create_po", description: "Issue the PO", status: "awaiting_approval", deps: ["t-draft"], attempts: 0, envelope: null },
  ],
  approvals: [approval(0, "project_manager"), approval(1, "finance")],
};

const routes = (role: string, mine: Approval[], all: Approval[] = mine) => ({
  "GET /me": { user_id: "u1", role, name: "Meena" },
  "GET /projects": [{ id: "p1", name: "Block A", location: "Pune" }],
  "GET /stream/events": quiet,
  "GET /overview": { now: "2026-12-06T10:30:00+00:00", active_jobs: [], jobs_total: 0, approvals_mine: mine, spend_today_inr: 0, alerts: [] },
  "GET /approvals?mine=true": mine,
  "GET /approvals?mine=false": all,
  [`GET /jobs/${JOB}`]: job,
});

describe("Approvals inbox", () => {
  it("shows the amount, vendor, evidence and confidence behind a decision", async () => {
    mockApi(routes("project_manager", [approval(0, "project_manager")]));
    renderApp(<App />, { route: "/approvals" });
    const card = await screen.findByRole("article", { name: "Issue po approval" });
    expect(within(card).getByText("₹31,42,146", { selector: "span.num" })).toBeInTheDocument();
    expect(await within(card).findByText("City Building Supply: ₹31,42,146")).toBeInTheDocument();
    expect(within(card).getByText("Landed total is ₹31,42,146")).toBeInTheDocument();
    expect(within(card).getByText("First order with this vendor")).toBeInTheDocument();
    expect(within(card).getByText("Order TMT bars for Block A")).toBeInTheDocument();
    expect(within(card).getByText("1 of 2")).toBeInTheDocument();
    await userEvent.click(within(card).getByRole("button", { name: /Source 1/ }));
    expect(await screen.findByText("(52000 per mt) x 40 + GST 18%")).toBeInTheDocument();
  });

  it("approves with one click and tells the server", async () => {
    const calls = mockApi({ ...routes("project_manager", [approval(0, "project_manager")]), "POST /approvals/a0/decide": { id: "a0", status: "approved" } });
    renderApp(<App />, { route: "/approvals" });
    await userEvent.click(await screen.findByRole("button", { name: "Approve" }));
    expect(calls.find((c) => c.method === "POST")?.body).toEqual({ approve: true });
  });

  it("rejects only with a reason and sends it", async () => {
    const calls = mockApi({ ...routes("project_manager", [approval(0, "project_manager")]), "POST /approvals/a0/decide": { id: "a0", status: "rejected" } });
    renderApp(<App />, { route: "/approvals" });
    await userEvent.click(await screen.findByRole("button", { name: "Reject" }));
    await userEvent.type(screen.getByLabelText("Reason for rejecting"), "Price is too high");
    await userEvent.click(screen.getByRole("button", { name: "Reject" }));
    expect(calls.find((c) => c.method === "POST")?.body).toEqual({ approve: false, reason: "Price is too high" });
  });

  it("shows the server's refusal on the card that was refused", async () => {
    mockApi({ ...routes("project_manager", [approval(0, "project_manager")]), "POST /approvals/a0/decide": () => problem(403, "amount exceeds the project_manager limit") });
    renderApp(<App />, { route: "/approvals" });
    await userEvent.click(await screen.findByRole("button", { name: "Approve" }));
    expect(await screen.findByRole("alert")).toHaveTextContent("amount exceeds the project_manager limit");
  });

  it("makes the finance step wait for the project manager's", async () => {
    mockApi(routes("finance", [approval(1, "finance")]));
    renderApp(<App />, { route: "/approvals" });
    expect(await screen.findByText("Waiting for the earlier step to be approved.")).toBeInTheDocument();
    expect(screen.queryByRole("button", { name: "Approve" })).not.toBeInTheDocument();
  });

  it("lists everything pending, including what the caller cannot decide", async () => {
    mockApi(routes("viewer", [], [approval(0, "project_manager", { can_decide: false })]));
    renderApp(<App />, { route: "/approvals" });
    expect(await screen.findByText("Nothing is waiting for you")).toBeInTheDocument();
    await userEvent.click(screen.getByRole("button", { name: "All pending" }));
    expect(await screen.findByText(/You cannot decide this one/)).toBeInTheDocument();
  });

  it("puts the count of waiting approvals beside the sidebar link", async () => {
    mockApi(routes("project_manager", [approval(0, "project_manager")]));
    renderApp(<App />, { route: "/approvals" });
    expect(await screen.findByLabelText("1 waiting for you")).toBeInTheDocument();
  });
});
