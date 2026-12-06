import { screen, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { afterEach, describe, expect, it, vi } from "vitest";
import { App } from "@/App";
import type { Overview, SilpEvent } from "@/lib/types";
import { mockApi, renderApp } from "@/test-utils";

afterEach(() => {
  vi.restoreAllMocks();
  sessionStorage.clear();
  localStorage.clear();
});

const quiet = () => new Response(new ReadableStream({ start() {} }), { status: 200 });
const NOW = "2026-12-06T10:30:00+00:00";

const overview: Overview = {
  now: NOW,
  jobs_total: 3,
  spend_today_inr: 1234.5,
  active_jobs: [
    { id: "01JOB0000000000000000AAAAA", project_id: "p1", status: "running", text: "Need 40 MT TMT bars at Baner", channel: "web", created_at: "2026-12-06T10:10:00+00:00", tasks_done: 3, tasks_total: 8 },
    { id: "01JOB0000000000000000BBBBB", project_id: "p2", status: "awaiting_approval", text: "Cement for Tower B", channel: "telegram", created_at: "2026-12-06T08:30:00+00:00", tasks_done: 5, tasks_total: 6 },
  ],
  approvals_mine: [
    { id: "a1", job_id: "01JOB0000000000000000BBBBB", project_id: "p2", task_id: "t", action: "issue_po", required_role: "finance", amount_inr: 3142146, status: "pending", step_index: 0, decided_by: null, amount_limited: true },
  ],
  alerts: [
    { seq: 9, ts: "2026-12-06T10:20:00+00:00", job_id: "01JOB0000000000000000AAAAA", project_id: "p1", severity: "danger", title: "2 lead-time risks (critical)" },
  ],
};
const events: SilpEvent[] = [
  { seq: 12, id: "e12", type: "approval_requested", actor: "svc", job_id: "01JOB0000000000000000BBBBB", task_id: null, ts: "2026-12-06T10:25:00+00:00", payload: { action: "issue_po" }, project_id: "p2" },
  { seq: 11, id: "e11", type: "job_created", actor: "u1", job_id: "01JOB0000000000000000AAAAA", task_id: null, ts: "2026-12-06T10:10:00+00:00", payload: { text: "Need 40 MT TMT bars at Baner" }, project_id: "p1" },
];

const routes = () => ({
  "GET /me": { user_id: "u1", role: "finance", name: "Meena" },
  "GET /projects": [{ id: "p1", name: "Block A", location: "Pune" }, { id: "p2", name: "Tower B", location: "Mumbai" }],
  "GET /stream/events": quiet,
  "GET /overview": overview,
  "GET /audit": events,
});

describe("Overview", () => {
  it("shows the four figures with the money in Indian grouping", async () => {
    mockApi(routes());
    renderApp(<App />);
    await screen.findByRole("table", { name: "Active jobs" });
    const figure = (label: string) => screen.getByText(label, { selector: "dt" }).nextElementSibling;
    expect(figure("Active jobs")).toHaveTextContent("2");
    expect(figure("Waiting for you")).toHaveTextContent("1");
    expect(figure("Model spend today")).toHaveTextContent("₹1,234.50");
    expect(figure("Alerts")).toHaveTextContent("1");
  });

  it("lists active jobs with status, progress and age against the system clock", async () => {
    mockApi(routes());
    renderApp(<App />);
    const table = await screen.findByRole("table", { name: "Active jobs" });
    const row = within(table).getByText("Need 40 MT TMT bars at Baner").closest("tr")!;
    expect(within(row).getByText("Running")).toBeInTheDocument();
    expect(within(row).getByText("3 / 8")).toBeInTheDocument();
    expect(within(row).getByText("20 min ago")).toBeInTheDocument();
    expect(within(row).getByText("Block A")).toBeInTheDocument();
  });

  it("shows what is waiting for me and the risk alerts in plain words", async () => {
    mockApi(routes());
    renderApp(<App />);
    expect(await screen.findByText("Issue PO")).toBeInTheDocument();
    expect(screen.getByText("₹31,42,146")).toBeInTheDocument();
    expect(screen.getByText("2 lead-time risks (critical)")).toBeInTheDocument();
  });

  it("shows live activity", async () => {
    mockApi(routes());
    renderApp(<App />);
    const list = await screen.findByRole("list", { name: "Recent activity" });
    expect(within(list).getByText(/Approval needed: Issue PO/)).toBeInTheDocument();
  });

  it("follows the project switcher", async () => {
    mockApi(routes());
    renderApp(<App />);
    const table = await screen.findByRole("table", { name: "Active jobs" });
    await userEvent.click(screen.getByRole("button", { name: /All projects/ }));
    await userEvent.click(await screen.findByRole("menuitem", { name: "Block A" }));
    expect(screen.queryByText("Cement for Tower B")).not.toBeInTheDocument();
    expect(within(table).getByText("Need 40 MT TMT bars at Baner")).toBeInTheDocument();
    expect(screen.getByText("Waiting for you", { selector: "dt" }).nextElementSibling).toHaveTextContent("0");
    expect(screen.getByText("Nothing needs your approval right now.")).toBeInTheDocument();
    expect(screen.queryByText(/Approval needed/)).not.toBeInTheDocument();
  });

  it("has an empty state and an error state", async () => {
    mockApi({ ...routes(), "GET /overview": { ...overview, active_jobs: [], approvals_mine: [], alerts: [] }, "GET /audit": [] });
    const { unmount } = renderApp(<App />);
    expect(await screen.findByText("No jobs are running")).toBeInTheDocument();
    expect(screen.getByText("No lead-time risks or failures to report.")).toBeInTheDocument();
    expect(screen.getByText("Nothing has happened yet.")).toBeInTheDocument();
    unmount();
    vi.restoreAllMocks();
    mockApi({ ...routes(), "GET /overview": () => new Response(JSON.stringify({ detail: "database is down" }), { status: 500 }) });
    renderApp(<App />);
    expect(await screen.findByRole("alert")).toHaveTextContent("database is down");
  });
});
