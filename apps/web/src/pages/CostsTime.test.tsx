import { screen, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { afterEach, describe, expect, it, vi } from "vitest";
import { App } from "@/App";
import type { Costs as CostsData } from "@/lib/types";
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

const costs: CostsData = {
  total_usd: 1.2, total_inr: 102, calls: 14, failed_calls: 1,
  by_model: [{ model: "openrouter/m", calls: 12, cost_usd: 1.2, cost_inr: 102, tokens: 9000 }, { model: "ollama/q", calls: 2, cost_usd: 0, cost_inr: 0, tokens: 500 }],
  by_provider: [{ provider: "openrouter", mode: "cloud", calls: 12, cost_inr: 102 }, { provider: "ollama", mode: "offline", calls: 2, cost_inr: 0 }],
  by_job: [{ key: "01JOB0000000000000000AAAAA", cost_inr: 80 }],
  by_skill: [{ key: "bom_extractor", cost_inr: 60 }, { key: "draft_rfq", cost_inr: 42 }],
  by_day: [{ day: "2026-12-05", cost_inr: 40 }, { day: "2026-12-06", cost_inr: 62 }],
  latency_ms: { p50: 900, p95: 2400, by_model: [{ model: "openrouter/m", p50: 950, p95: 2500, calls: 12 }, { model: "ollama/q", p50: 400, p95: 600, calls: 2 }] },
};

describe("Costs and performance", () => {
  it("shows spend, speed and what is free", async () => {
    mockApi({ ...base(), "GET /metrics/costs": costs });
    renderApp(<App />, { route: "/costs" });
    expect((await screen.findAllByText("₹102")).length).toBeGreaterThan(0);
    expect(screen.getByText("$1.20")).toBeInTheDocument();
    expect(screen.getByText("1 failed")).toBeInTheDocument();
    expect(screen.getByText("Offline, free")).toBeInTheDocument();
    const skills = screen.getByRole("list", { name: "Spend by skill" });
    expect(within(skills).getByText("BOM extractor")).toBeInTheDocument();
    expect(within(screen.getByRole("list", { name: "Spend by job" })).getByText("Job 0AAAAA")).toBeInTheDocument();
    expect(within(screen.getByRole("table", { name: "Speed by model" })).getByText("ollama/q")).toBeInTheDocument();
  });

  it("has an empty state before anything has run", async () => {
    mockApi({ ...base(), "GET /metrics/costs": { ...costs, calls: 0 } });
    renderApp(<App />, { route: "/costs" });
    expect(await screen.findByText("No model calls yet")).toBeInTheDocument();
  });

  it("says why when costs cannot be read", async () => {
    mockApi({ ...base("viewer"), "GET /metrics/costs": () => problem(403, "role viewer may not view costs") });
    renderApp(<App />, { route: "/costs" });
    expect(await screen.findByRole("alert")).toHaveTextContent("role viewer may not view costs");
  });
});

const clock = (sim: boolean, speed = 1) => ({ sim_mode: sim, now: "2026-12-06T10:00:00+00:00", speed });

describe("Time machine", () => {
  it("is not in the sidebar outside simulation mode, and says so if opened", async () => {
    mockApi({ ...base(), "GET /clock": clock(false) });
    renderApp(<App />, { route: "/time" });
    expect(await screen.findByText("Simulation mode is off")).toBeInTheDocument();
    expect(screen.queryByRole("link", { name: /Time machine/ })).not.toBeInTheDocument();
  });

  it("appears in the sidebar in simulation mode", async () => {
    mockApi({ ...base(), "GET /clock": clock(true) });
    renderApp(<App />, { route: "/time" });
    expect(await screen.findByRole("link", { name: /Time machine/ })).toBeInTheDocument();
  });

  it("changes speed and jumps forward from the simulated now", async () => {
    const calls = mockApi({ ...base(), "GET /clock": clock(true), "POST /sim/clock": { now: "2026-12-06T11:00:00+00:00", speed: 60 } });
    renderApp(<App />, { route: "/time" });
    await userEvent.click(await screen.findByRole("button", { name: "60x" }));
    await userEvent.click(screen.getByRole("button", { name: "+1 hour" }));
    const bodies = calls.filter((c) => c.method === "POST").map((c) => c.body);
    expect(bodies).toEqual([{ speed: 60 }, { jump_to: "2026-12-06T11:00:00.000Z" }]);
  });

  it("shows the server's refusal", async () => {
    mockApi({ ...base(), "GET /clock": clock(true), "POST /sim/clock": () => problem(422, "cannot move time backwards") });
    renderApp(<App />, { route: "/time" });
    await userEvent.click(await screen.findByRole("button", { name: "+1 day" }));
    expect(await screen.findByRole("alert")).toHaveTextContent("cannot move time backwards");
  });

  it("is read-only for anyone but an admin", async () => {
    mockApi({ ...base("project_manager"), "GET /clock": clock(true) });
    renderApp(<App />, { route: "/time" });
    expect(await screen.findByText("Only an admin can change the clock.")).toBeInTheDocument();
    expect(screen.queryByRole("button", { name: "+1 day" })).not.toBeInTheDocument();
  });
});
