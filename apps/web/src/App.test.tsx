import { screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { afterEach, describe, expect, it, vi } from "vitest";
import { App } from "./App";
import { mockApi, problem, renderApp } from "./test-utils";

afterEach(() => {
  vi.restoreAllMocks();
  sessionStorage.clear();
});

// The live stream is exercised in sse.test.ts; here it just stays quiet.
const quiet = () => new Response(new ReadableStream({ start() {} }), { status: 200 });
const ME = { user_id: "u1", role: "project_manager", name: "Priya" };
const base = {
  "GET /me": ME,
  "GET /projects": [{ id: "p1", name: "Block A", location: "Pune" }],
  "GET /stream/events": quiet,
  "GET /overview": { now: "2026-12-06T10:30:00+00:00", active_jobs: [], jobs_total: 0, approvals_mine: [], spend_today_inr: 0, alerts: [] },
  "GET /audit": [],
};

describe("signing in", () => {
  it("sends a signed-out visitor to the sign-in page", async () => {
    mockApi({});
    renderApp(<App />, { signedIn: false });
    expect(await screen.findByRole("heading", { name: "Sign in" })).toBeInTheDocument();
  });

  it("explains a wrong key and does not keep it", async () => {
    mockApi({ "GET /me": () => problem(401, "invalid or missing API key") });
    renderApp(<App />, { signedIn: false });
    await userEvent.type(await screen.findByLabelText("API key"), "silp_wrong");
    await userEvent.click(screen.getByRole("button", { name: "Sign in" }));
    expect(await screen.findByText("That key was not recognised. Check it and try again.")).toBeInTheDocument();
    expect(sessionStorage.getItem("silp.key")).toBeNull();
  });

  it("signs in with a good key and shows who is signed in", async () => {
    mockApi(base);
    renderApp(<App />, { signedIn: false });
    await userEvent.type(await screen.findByLabelText("API key"), "silp_good");
    await userEvent.click(screen.getByRole("button", { name: "Sign in" }));
    expect(await screen.findByRole("heading", { name: "Overview" })).toBeInTheDocument();
    expect(screen.getByRole("button", { name: /Priya/ })).toBeInTheDocument();
    expect(sessionStorage.getItem("silp.key")).toBe("silp_good");
  });

  it("returns to sign-in when the saved key has stopped working", async () => {
    mockApi({ "GET /me": () => problem(401, "invalid or missing API key") });
    renderApp(<App />);
    expect(await screen.findByRole("heading", { name: "Sign in" })).toBeInTheDocument();
    expect(sessionStorage.getItem("silp.key")).toBeNull();
  });
});

describe("the shell", () => {
  it("shows the current role without allowing self-promotion", async () => {
    mockApi(base);
    renderApp(<App />);
    expect(await screen.findByTitle("Your role")).toHaveTextContent("Project manager");
    expect(screen.queryByRole("combobox", { name: "Role for Priya" })).not.toBeInTheDocument();
  });

  it("shows the project switcher, navigation and search", async () => {
    mockApi(base);
    renderApp(<App />);
    expect(await screen.findByRole("navigation", { name: "Main" })).toBeInTheDocument();
    expect(screen.getByRole("link", { name: "Overview" })).toHaveAttribute("href", "/");
    expect(screen.getByRole("button", { name: /Search or jump to/ })).toBeInTheDocument();
    expect(screen.getByRole("button", { name: /All projects/ })).toBeInTheDocument();
  });

  it("opens the command palette with Ctrl+K and signs out from it", async () => {
    mockApi({ ...base, "GET /jobs": [] });
    renderApp(<App />);
    await screen.findByRole("navigation", { name: "Main" });
    await userEvent.keyboard("{Control>}k{/Control}");
    expect(await screen.findByRole("dialog", { name: "Command palette" })).toBeInTheDocument();
    expect(screen.getByText("Block A")).toBeInTheDocument();
    await userEvent.click(screen.getByText("Sign out"));
    await waitFor(() => expect(screen.getByRole("heading", { name: "Sign in" })).toBeInTheDocument());
  });

  it("remembers the chosen project", async () => {
    mockApi(base);
    renderApp(<App />);
    await userEvent.click(await screen.findByRole("button", { name: /All projects/ }));
    await userEvent.click(await screen.findByRole("menuitem", { name: "Block A" }));
    expect(localStorage.getItem("silp.project")).toBe("p1");
    expect(await screen.findByRole("button", { name: /Block A/ })).toBeInTheDocument();
    localStorage.clear();
  });

  it("has a skip link and a page that does not exist", async () => {
    mockApi(base);
    renderApp(<App />, { route: "/nowhere" });
    expect(await screen.findByText("That page does not exist")).toBeInTheDocument();
    expect(screen.getByRole("link", { name: "Skip to content" })).toHaveAttribute("href", "#main");
  });
});
