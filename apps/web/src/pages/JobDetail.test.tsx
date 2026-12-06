import { fireEvent, screen, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { afterEach, describe, expect, it, vi } from "vitest";
import { App } from "@/App";
import type { Envelope, Job, SilpEvent } from "@/lib/types";
import { mockApi, renderApp } from "@/test-utils";

// React Flow's drag handler (d3-zoom) needs a real browser mousedown, so graph nodes are
// clicked with a plain click event here. The browser tests in e2e/ do the real thing.
const clickNode = async (text: string) => fireEvent.click(await screen.findByText(text));

afterEach(() => {
  vi.restoreAllMocks();
  sessionStorage.clear();
  localStorage.clear();
});

const quiet = () => new Response(new ReadableStream({ start() {} }), { status: 200 });

const bomEnvelope: Envelope = {
  skill: "bom_extractor",
  skill_version: "1.0.0",
  status: "ok",
  data: { items: [{ line_id: "L1" }] },
  claims: [{ id: "k1", path: "$.items[0]", text: "L1 is 40 MT of TMT Fe500D", citation_ids: ["c1"] }],
  citations: [{ id: "c1", kind: "document", ref: "boq.csv row 2", snippet: "TMT Fe500D, 40, MT", retrieved_at: "2026-12-06T10:00:00Z" }],
  confidence: 0.93,
  confidence_breakdown: { source_coverage: 1, grounding: 0.9, self_consistency: 0.9, parse_quality: 0.95 },
  warnings: ["One row had no unit and was skipped"],
  usage: { model: "openrouter/m", cost_inr: 1.5, latency_ms: 1200 },
};

const job = (extra: Partial<Job> = {}): Job => ({
  id: "01JOB0000000000000000AAAAA",
  project_id: "p1",
  status: "running",
  text: "Need 40 MT TMT bars at Baner",
  channel: "telegram",
  requester_id: "u1",
  plan_version: 1,
  approvals: [],
  tasks: [
    { id: "t1", skill: "bom_extractor", type: "extract_bom", description: "Read the BOQ", status: "done", deps: [], attempts: 1, envelope: bomEnvelope },
    { id: "t2", skill: "vendor_discovery", type: "discover_vendors", description: "Find vendors near Pune", status: "running", deps: [], attempts: 2, envelope: null },
    { id: "t3", skill: "draft_rfq", type: "custom_skill", description: "Draft the RFQ", status: "pending", deps: ["t1", "t2"], attempts: 0, envelope: null },
  ],
  ...extra,
});

const ev = (seq: number, type: string, actor: string, payload: Record<string, unknown> = {}, task_id: string | null = null): SilpEvent => ({
  seq, id: `e${seq}`, type, actor, job_id: "01JOB0000000000000000AAAAA", task_id, ts: `2026-12-06T10:0${seq}:00+00:00`, payload,
});
const events = [
  ev(1, "job_created", "u1", { text: "Need 40 MT TMT bars at Baner" }),
  ev(2, "skill_started", "svc", { skill: "vendor_discovery", attempt: 2 }, "t2"),
  ev(3, "skill_finished", "svc", { skill: "bom_extractor", status: "ok", confidence: 0.93 }, "t1"),
];

const routes = (role = "project_manager", j: Job = job()) => ({
  "GET /me": { user_id: "u1", role, name: "Priya" },
  "GET /projects": [{ id: "p1", name: "Block A", location: "Pune" }],
  "GET /stream/events": quiet,
  [`GET /jobs/${j.id}`]: j,
  [`GET /jobs/${j.id}/events?limit=1000`]: events,
});
const open = (calls: Record<string, unknown> = routes()) => {
  const log = mockApi(calls);
  renderApp(<App />, { route: "/jobs/01JOB0000000000000000AAAAA" });
  return log;
};

describe("Job detail", () => {
  it("shows the request, its state and what the agent is doing now", async () => {
    open();
    expect(await screen.findByRole("heading", { name: "Need 40 MT TMT bars at Baner" })).toBeInTheDocument();
    const now = screen.getByRole("heading", { name: "Now" }).closest("section")!;
    expect(within(now).getByText("Running vendor_discovery")).toBeInTheDocument();
    expect(within(now).getByText("Find vendors near Pune (attempt 2)")).toBeInTheDocument();
    expect(within(now).getByRole("list", { name: "Latest steps" })).toHaveTextContent("Started vendor_discovery (attempt 2)");
  });

  it("draws every step of the plan with its state", async () => {
    open();
    const graph = await screen.findByRole("group", { name: "Plan graph" });
    expect(within(graph).getByText("Read the BOQ")).toBeInTheDocument();
    expect(within(graph).getByText("Find vendors near Pune")).toBeInTheDocument();
    expect(within(graph).getByText("Draft the RFQ")).toBeInTheDocument();
    expect(within(graph).getByText("Done")).toBeInTheDocument();
    expect(within(graph).getByText("Running")).toBeInTheDocument();
  });

  it("opens a step to show its claims, sources and confidence", async () => {
    open();
    await clickNode("Read the BOQ");
    const panel = await screen.findByRole("complementary", { name: "Step bom_extractor" });
    expect(within(panel).getByText("L1 is 40 MT of TMT Fe500D")).toBeInTheDocument();
    expect(within(panel).getByRole("button", { name: /Confidence 93%/ })).toBeInTheDocument();
    expect(within(panel).getByText("One row had no unit and was skipped")).toBeInTheDocument();
    await userEvent.click(within(panel).getByRole("button", { name: "Source 1: boq.csv row 2" }));
    expect(await screen.findByText("TMT Fe500D, 40, MT")).toBeInTheDocument();
    await userEvent.click(within(panel).getByRole("button", { name: "Close step" }));
    expect(screen.queryByRole("complementary", { name: "Step bom_extractor" })).not.toBeInTheDocument();
  });

  it("says a step has no result yet", async () => {
    open();
    await clickNode("Find vendors near Pune");
    expect(await screen.findByText("No result yet")).toBeInTheDocument();
  });

  it("filters the timeline by type and actor, and expands an event", async () => {
    open();
    const timeline = await screen.findByRole("list", { name: "Job timeline" });
    expect(within(timeline).getAllByRole("listitem")).toHaveLength(3);
    await userEvent.selectOptions(screen.getByLabelText("Type"), "skill_started");
    expect(within(screen.getByRole("list", { name: "Job timeline" })).getAllByRole("listitem")).toHaveLength(1);
    await userEvent.selectOptions(screen.getByLabelText("Actor"), "u1");
    expect(await screen.findByText("No events match")).toBeInTheDocument();
    await userEvent.selectOptions(screen.getByLabelText("Type"), "");
    await userEvent.selectOptions(screen.getByLabelText("Actor"), "");
    await userEvent.click(within(screen.getByRole("list", { name: "Job timeline" })).getByText(/Finished bom_extractor: ok, 93% confident/));
    expect(await screen.findByText(/"confidence": 0.93/)).toBeInTheDocument();
  });

  it("lets a project manager pause a running job", async () => {
    const calls = open({ ...routes(), "POST /jobs/01JOB0000000000000000AAAAA/pause": job({ status: "paused" }) });
    await userEvent.click(await screen.findByRole("button", { name: "Pause" }));
    expect(calls.some((c) => c.method === "POST" && c.path.endsWith("/pause"))).toBe(true);
  });

  it("offers no controls to someone who may not use them", async () => {
    open(routes("viewer"));
    await screen.findByRole("heading", { name: "Need 40 MT TMT bars at Baner" });
    expect(screen.queryByRole("button", { name: "Pause" })).not.toBeInTheDocument();
  });

  it("answers a question with its sources", async () => {
    const answer: Envelope = { ...bomEnvelope, skill: "status_qa", data: { answer: "Two of three steps are done." } };
    const calls = open({ ...routes(), "POST /jobs/01JOB0000000000000000AAAAA/ask": answer });
    await userEvent.type(await screen.findByLabelText("Your question"), "Where is it?");
    await userEvent.click(screen.getByRole("button", { name: "Ask" }));
    expect(await screen.findByText("Two of three steps are done.")).toBeInTheDocument();
    expect(calls.find((c) => c.path.endsWith("/ask"))?.body).toEqual({ question: "Where is it?" });
  });

  it("shows when the plan is waiting for confirmation", async () => {
    const j = job({ status: "plan_review" });
    const calls = open({ ...routes("project_manager", j), "POST /jobs/01JOB0000000000000000AAAAA/confirm-plan": j });
    await userEvent.click(await screen.findByRole("button", { name: "Confirm plan" }));
    expect(calls.find((c) => c.path.endsWith("/confirm-plan"))?.body).toEqual({});
  });

  it("shows an error when the job cannot be loaded", async () => {
    mockApi({ ...routes(), "GET /jobs/01JOB0000000000000000AAAAA": () => new Response(JSON.stringify({ detail: "job 01JOB… not found" }), { status: 404 }) });
    renderApp(<App />, { route: "/jobs/01JOB0000000000000000AAAAA" });
    expect(await screen.findByRole("alert")).toHaveTextContent("not found");
  });
});
