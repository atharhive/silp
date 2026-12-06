import { screen, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { afterEach, describe, expect, it, vi } from "vitest";
import { App } from "@/App";
import type { Invention } from "@/lib/types";
import { mockApi, problem, renderApp } from "@/test-utils";

afterEach(() => {
  vi.restoreAllMocks();
  sessionStorage.clear();
  localStorage.clear();
});

const quiet = () => new Response(new ReadableStream({ start() {} }), { status: 200 });
const base = (role = "admin") => ({
  "GET /me": { user_id: "u1", role, name: "Asha" },
  "GET /projects": [{ id: "p1", name: "Block A", location: "Pune" }],
  "GET /stream/events": quiet,
});
const inv = (extra: Partial<Invention> = {}): Invention => ({
  id: "s1", name: "bar_bending_weights", version: "1.0.0", status: "pending_approval",
  description: "Convert a rebar schedule into weights", created_at: "2026-12-06T10:00:00+00:00",
  approved_by: null, decided_at: null, decision_reason: null, sandbox_level: "container", scan: [],
  tests: { ok: true, output: { total: 3, passed: 3, failed: [] }, detail: "", duration_ms: 900, timed_out: false },
  risk_notes: ["Uses d^2/162 kg per metre"], uses: 0,
  files: { "skill.py": "def run(data):\n    return {}", "test_skill.py": "from skill import run" }, ...extra,
});

describe("Inventions", () => {
  it("lists skills with status, tests and sandbox", async () => {
    mockApi({ ...base(), "GET /inventions": [inv(), inv({ id: "s2", name: "evil_skill", status: "rejected_by_scan", tests: null })] });
    renderApp(<App />, { route: "/inventions" });
    const table = await screen.findByRole("table", { name: "Inventions" });
    expect(within(table).getByText("Waiting for an admin")).toBeInTheDocument();
    expect(within(table).getByText("3 / 3")).toBeInTheDocument();
    expect(within(table).getByText("Refused by the safety scan")).toBeInTheDocument();
  });

  it("shows the code, scan, tests and risk notes, and lets an admin approve", async () => {
    const approved = inv({ status: "active", decided_at: "2026-12-06T11:00:00+00:00" });
    let decided = false;
    const calls = mockApi({
      ...base(), "GET /inventions": () => Response.json([decided ? approved : inv()]),
      "GET /inventions/s1": () => Response.json(decided ? approved : inv()),
      "POST /inventions/s1/decide": () => ((decided = true), Response.json(approved)),
    });
    renderApp(<App />, { route: "/inventions" });
    await userEvent.click(await screen.findByText("bar_bending_weights"));
    expect(await screen.findByText("3 of 3 passed")).toBeInTheDocument();
    expect(screen.getByText("Uses d^2/162 kg per metre")).toBeInTheDocument();
    expect(screen.getByText("skill.py")).toBeInTheDocument();
    await userEvent.click(screen.getByRole("button", { name: "Approve and activate" }));
    expect(await screen.findByText(/Approved/)).toBeInTheDocument();
    expect(calls.find((c) => c.method === "POST")?.body).toEqual({ approve: true });
  });

  it("needs a reason to reject", async () => {
    const calls = mockApi({ ...base(), "GET /inventions": [inv()], "GET /inventions/s1": inv(), "POST /inventions/s1/decide": inv({ status: "rejected" }) });
    renderApp(<App />, { route: "/inventions" });
    await userEvent.click(await screen.findByText("bar_bending_weights"));
    await userEvent.click(await screen.findByRole("button", { name: "Reject" }));
    expect(screen.getAllByRole("button", { name: "Reject" })[0]).toBeDisabled();
    await userEvent.type(screen.getByLabelText("Reason for rejecting"), "Not needed");
    await userEvent.click(screen.getAllByRole("button", { name: "Reject" })[0]!);
    expect(calls.find((c) => c.method === "POST")?.body).toEqual({ approve: false, reason: "Not needed" });
  });

  it("explains a refusal and warns about the reduced sandbox", async () => {
    const refused = inv({ status: "rejected_by_scan", tests: null, sandbox_level: "reduced", scan: [{ severity: "error", rule: "import", line: 1, message: "skill.py: import of 'os' is not allowed" }] });
    mockApi({ ...base(), "GET /inventions": [refused], "GET /inventions/s1": refused });
    renderApp(<App />, { route: "/inventions" });
    await userEvent.click(await screen.findByText("bar_bending_weights"));
    expect(await screen.findByText(/import of 'os' is not allowed/)).toBeInTheDocument();
    expect(screen.getByText(/no network isolation/)).toBeInTheDocument();
    expect(screen.getByText(/the safety scan stopped it first/)).toBeInTheDocument();
    expect(screen.queryByRole("button", { name: "Approve and activate" })).not.toBeInTheDocument();
  });

  it("asks for a new skill and shows the server's reason when it cannot", async () => {
    mockApi({ ...base("project_manager"), "GET /inventions": [], "POST /inventions": () => problem(503, "no model is configured to write skills") });
    renderApp(<App />, { route: "/inventions" });
    await userEvent.click(await screen.findByRole("button", { name: "Ask for a new skill" }));
    await userEvent.type(screen.getByLabelText("What should the skill do?"), "Convert a rebar schedule");
    await userEvent.click(screen.getByRole("button", { name: "Write it" }));
    expect(await screen.findByText("no model is configured to write skills")).toBeInTheDocument();
  });

  it("does not offer approval or requests to a viewer", async () => {
    mockApi({ ...base("viewer"), "GET /inventions": [inv()], "GET /inventions/s1": inv() });
    renderApp(<App />, { route: "/inventions" });
    await userEvent.click(await screen.findByText("bar_bending_weights"));
    expect(await screen.findByText(/An admin has to approve/)).toBeInTheDocument();
    expect(screen.queryByRole("button", { name: "Ask for a new skill" })).not.toBeInTheDocument();
  });

  it("has an empty state", async () => {
    mockApi({ ...base(), "GET /inventions": [] });
    renderApp(<App />, { route: "/inventions" });
    expect(await screen.findByText("Nothing invented yet")).toBeInTheDocument();
  });
});
