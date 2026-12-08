import { screen, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { afterEach, describe, expect, it, vi } from "vitest";
import { App } from "@/App";
import type { JobSummary } from "@/lib/types";
import { mockApi, problem, renderApp } from "@/test-utils";

afterEach(() => {
  vi.restoreAllMocks();
  sessionStorage.clear();
  localStorage.clear();
});

const quiet = () => new Response(new ReadableStream({ start() {} }), { status: 200 });
const jobs: JobSummary[] = [
  { id: "01JOB0000000000000000AAAAA", project_id: "p1", status: "running", text: "Need 40 MT TMT bars", channel: "web", created_at: "2026-12-06T10:10:00+00:00", tasks_done: 1, tasks_total: 4 },
  { id: "01JOB0000000000000000BBBBB", project_id: "p1", status: "done", text: "Sand for Block A", channel: "telegram", created_at: "2026-12-05T10:10:00+00:00", tasks_done: 3, tasks_total: 3 },
];
const base = {
  "GET /me": { user_id: "u1", role: "project_manager", name: "Priya" },
  "GET /projects": [{ id: "p1", name: "Block A", location: "Pune" }],
  "GET /stream/events": quiet,
  "GET /jobs?limit=100": jobs,
};

describe("Jobs", () => {
  it("lists jobs with status and progress", async () => {
    mockApi(base);
    renderApp(<App />, { route: "/jobs" });
    const table = await screen.findByRole("table", { name: "Jobs" });
    expect(within(table).getByText("Need 40 MT TMT bars")).toBeInTheDocument();
    expect(within(table).getByText("1 / 4")).toBeInTheDocument();
    expect(within(table).getByText("Done")).toBeInTheDocument();
  });


  it("creates a project", async () => {
    const calls = mockApi({
      ...base,
      "GET /projects": [],
      "POST /projects": { id: "p2", name: "Block B", location: "Pune" },
      "GET /jobs?limit=100": [],
      "GET /jobs?project_id=p2&limit=100": [],
    });
    renderApp(<App />, { route: "/jobs" });
    await userEvent.click(await screen.findByRole("button", { name: "New project" }));
    await userEvent.type(screen.getByLabelText("Project name"), "Block B");
    await userEvent.type(screen.getByLabelText("Location"), "Pune");
    await userEvent.click(screen.getByRole("button", { name: "Create project" }));
    expect(calls.find((c) => c.method === "POST" && c.path.includes("/projects"))?.body).toEqual({
      name: "Block B",
      location: "Pune",
    });
  });

  it("starts a request and opens the new job", async () => {
    const calls = mockApi({
      ...base,
      "POST /jobs": { id: "01JOB0000000000000000CCCCC" },
      "GET /jobs/01JOB0000000000000000CCCCC": { ...jobs[0], id: "01JOB0000000000000000CCCCC", text: "Cement for Block A", requester_id: "u1", plan_version: 1, tasks: [], approvals: [] },
      "GET /jobs/01JOB0000000000000000CCCCC/events?limit=1000": [],
    });
    renderApp(<App />, { route: "/jobs" });
    await userEvent.click(await screen.findByRole("button", { name: "New request" }));
    await userEvent.type(screen.getByLabelText("What is needed"), "Cement for Block A");
    await userEvent.click(screen.getByRole("button", { name: "Start" }));
    expect(await screen.findByRole("heading", { name: "Cement for Block A" })).toBeInTheDocument();
    expect(calls.find((c) => c.method === "POST")?.body).toEqual({ project_id: "p1", text: "Cement for Block A" });
  });

  it("shows the server's reason when a request is refused", async () => {
    mockApi({ ...base, "POST /jobs": () => problem(403, "role viewer may not raise_material_request") });
    renderApp(<App />, { route: "/jobs" });
    await userEvent.click(await screen.findByRole("button", { name: "New request" }));
    await userEvent.type(screen.getByLabelText("What is needed"), "Cement");
    await userEvent.click(screen.getByRole("button", { name: "Start" }));
    expect(await screen.findByText("role viewer may not raise_material_request")).toBeInTheDocument();
  });

  it("has an empty state", async () => {
    mockApi({ ...base, "GET /jobs?limit=100": [] });
    renderApp(<App />, { route: "/jobs" });
    expect(await screen.findByText("No jobs yet")).toBeInTheDocument();
  });
});
