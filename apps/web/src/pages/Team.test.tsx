import { screen, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { afterEach, describe, expect, it, vi } from "vitest";
import { App } from "@/App";
import type { Policy, User } from "@/lib/types";
import { mockApi, problem, renderApp } from "@/test-utils";

afterEach(() => {
  vi.restoreAllMocks();
  sessionStorage.clear();
  localStorage.clear();
});

const quiet = () => new Response(new ReadableStream({ start() {} }), { status: 200 });
const admin = {
  "GET /me": { user_id: "u1", role: "admin", name: "Asha" },
  "GET /projects": [{ id: "p1", name: "Block A", location: "Pune" }],
  "GET /stream/events": quiet,
};
const users: User[] = [
  { id: "u1", name: "Asha", email: "asha@x.in", role: "admin", is_active: true, telegram_linked: true, active_keys: 1 },
  { id: "u2", name: "Ravi", email: null, role: "site_engineer", is_active: true, telegram_linked: false, active_keys: 0 },
];
const policy: Policy = {
  limits_inr: { project_manager: 500000, finance: 5000000 },
  escalation_hours: 24,
  first_time_vendor_role: "project_manager",
  always_human: ["send_rfq", "issue_po"],
  rules: [],
  load_error: null,
  can_edit: true,
};
const routes = { ...admin, "GET /admin/users": users, "GET /admin/policies": policy };

describe("Team and roles", () => {
  it("lists people with role and Telegram state", async () => {
    mockApi(routes);
    renderApp(<App />, { route: "/team" });
    const table = await screen.findByRole("table", { name: "People" });
    expect(within(table).getByText("Ravi")).toBeInTheDocument();
    expect(within(table).getByText("Linked")).toBeInTheDocument();
    expect(within(table).getByRole("button", { name: "Link Telegram for Ravi" })).toBeInTheDocument();
  });

  it("is closed to everyone but an admin", async () => {
    mockApi({ ...routes, "GET /me": { user_id: "u3", role: "project_manager", name: "Priya" } });
    renderApp(<App />, { route: "/team" });
    expect(await screen.findByText("Only an admin can see this page")).toBeInTheDocument();
    expect(screen.queryByRole("link", { name: /Team and roles/ })).not.toBeInTheDocument();
  });

  it("adds a person and shows the API key once", async () => {
    const calls = mockApi({ ...routes, "POST /admin/users": { user_id: "u9", role: "finance", api_key: "silp_secret_123" } });
    renderApp(<App />, { route: "/team" });
    await userEvent.click(await screen.findByRole("button", { name: "Add person" }));
    await userEvent.type(screen.getByLabelText("Name"), "Meena");
    await userEvent.selectOptions(screen.getByLabelText("Role"), "finance");
    await userEvent.click(screen.getByRole("button", { name: "Add" }));
    expect(await screen.findByText("silp_secret_123")).toBeInTheDocument();
    expect(screen.getByText(/shown once/)).toBeInTheDocument();
    expect(calls.find((c) => c.method === "POST")?.body).toEqual({ name: "Meena", role: "finance", issue_key: true });
  });

  it("shows the server's reason when adding fails", async () => {
    mockApi({ ...routes, "POST /admin/users": () => problem(409, "a user with email m@x.in already exists") });
    renderApp(<App />, { route: "/team" });
    await userEvent.click(await screen.findByRole("button", { name: "Add person" }));
    await userEvent.type(screen.getByLabelText("Name"), "Meena");
    await userEvent.click(screen.getByRole("button", { name: "Add" }));
    expect(await screen.findByText("a user with email m@x.in already exists")).toBeInTheDocument();
  });

  it("makes a Telegram link code for someone", async () => {
    const calls = mockApi({ ...routes, "POST /admin/telegram/link-code": { code: "K7P2QX", expires_at: "2026-12-06T11:00:00+00:00" } });
    renderApp(<App />, { route: "/team" });
    await userEvent.click(await screen.findByRole("button", { name: "Link Telegram for Ravi" }));
    expect(await screen.findByText("K7P2QX")).toBeInTheDocument();
    expect(calls.find((c) => c.path.endsWith("link-code"))?.body).toEqual({ user_id: "u2" });
  });
});

describe("Approval limits editor", () => {
  it("shows the limits in force and saves a change", async () => {
    const saved = { ...policy, limits_inr: { project_manager: 100000, finance: 3000000 } };
    const calls = mockApi({ ...routes, "PUT /admin/policies": saved });
    renderApp(<App />, { route: "/team" });
    const pm = await screen.findByLabelText("Project manager limit (₹)");
    expect(pm).toHaveValue("500000");
    expect(screen.getByRole("button", { name: "Save limits" })).toBeDisabled();
    await userEvent.clear(pm);
    await userEvent.type(pm, "1,00,000");
    const fin = screen.getByLabelText("Finance limit (₹)");
    await userEvent.clear(fin);
    await userEvent.type(fin, "30,00,000");
    await userEvent.click(screen.getByRole("button", { name: "Save limits" }));
    expect(await screen.findByText(/The limits now in force are ₹1,00,000 and ₹30,00,000/)).toBeInTheDocument();
    expect(calls.find((c) => c.method === "PUT")?.body).toEqual({
      project_manager_limit_inr: 100000, finance_limit_inr: 3000000, escalation_hours: 24, first_time_vendor_role: "project_manager",
    });
  });

  it("will not send limits the server would refuse", async () => {
    const calls = mockApi(routes);
    renderApp(<App />, { route: "/team" });
    const pm = await screen.findByLabelText("Project manager limit (₹)");
    await userEvent.clear(pm);
    await userEvent.type(pm, "9000000");
    expect(screen.getByText("Finance's limit must be higher than the project manager's")).toBeInTheDocument();
    expect(screen.getByRole("button", { name: "Save limits" })).toBeDisabled();
    expect(calls.some((c) => c.method === "PUT")).toBe(false);
  });

  it("shows the server's refusal and says which rules cannot be edited", async () => {
    mockApi({ ...routes, "PUT /admin/policies": () => problem(422, "escalation_hours must be 1-720") });
    renderApp(<App />, { route: "/team" });
    const hours = await screen.findByLabelText("Escalate after (hours)");
    await userEvent.clear(hours);
    await userEvent.type(hours, "48");
    await userEvent.click(screen.getByRole("button", { name: "Save limits" }));
    expect(await screen.findByRole("alert")).toHaveTextContent("escalation_hours must be 1-720");
    expect(screen.getByText(/Always needs a person, whatever the amount: Send rfq, Issue po/)).toBeInTheDocument();
  });

  it("warns when the saved policy file is unreadable", async () => {
    mockApi({ ...routes, "GET /admin/policies": { ...policy, load_error: "bad yaml" } });
    renderApp(<App />, { route: "/team" });
    expect(await screen.findByText(/last good one is in use: bad yaml/)).toBeInTheDocument();
  });
});
