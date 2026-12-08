import { screen } from "@testing-library/react";
import { afterEach, describe, expect, it, vi } from "vitest";
import { App } from "@/App";
import { mockApi, renderApp } from "@/test-utils";

afterEach(() => {
  vi.restoreAllMocks();
  sessionStorage.clear();
});

describe("Login", () => {
  it("hides Register when the server has registration switched off", async () => {
    mockApi({ "GET /register": { enabled: false } });
    renderApp(<App />, { signedIn: false });
    expect(await screen.findByText(/Ask your Silp admin/)).toBeInTheDocument();
    expect(screen.queryByRole("tab", { name: "Register" })).not.toBeInTheDocument();
  });

  it("offers a read-only account when registration is open", async () => {
    mockApi({ "GET /register": { enabled: true } });
    renderApp(<App />, { signedIn: false });
    expect(await screen.findByRole("tab", { name: "Register" })).toBeInTheDocument();
  });
});
