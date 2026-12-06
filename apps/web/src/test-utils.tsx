import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { render } from "@testing-library/react";
import type { ReactElement } from "react";
import { MemoryRouter } from "react-router-dom";
import { vi } from "vitest";
import { AuthProvider } from "@/lib/auth";

export type Handler = (url: string, init?: RequestInit) => unknown;

/** Replace fetch with canned answers keyed by "METHOD /path". Unknown calls fail the test. */
export function mockApi(routes: Record<string, Handler | unknown>) {
  const calls: { method: string; path: string; body?: unknown }[] = [];
  vi.spyOn(globalThis, "fetch").mockImplementation(async (input, init) => {
    const url = String(input);
    const path = url.replace("/api/v1", "");
    const method = init?.method ?? "GET";
    const body = typeof init?.body === "string" ? JSON.parse(init.body) : undefined;
    calls.push({ method, path, body });
    const hit = routes[`${method} ${path}`] ?? routes[`${method} ${path.split("?")[0]}`];
    if (hit === undefined) throw new Error(`unexpected request: ${method} ${path}`);
    const result = typeof hit === "function" ? (hit as Handler)(path, init) : hit;
    if (result instanceof Response) return result;
    return new Response(JSON.stringify(result), { status: 200, headers: { "content-type": "application/json" } });
  });
  return calls;
}

export const problem = (status: number, detail: string) =>
  new Response(JSON.stringify({ title: "Error", detail, status }), {
    status,
    headers: { "content-type": "application/problem+json" },
  });

export function renderApp(ui: ReactElement, { route = "/", signedIn = true } = {}) {
  if (signedIn) sessionStorage.setItem("silp.key", "silp_test");
  const queries = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  return render(
    <QueryClientProvider client={queries}>
      <MemoryRouter initialEntries={[route]}>
        <AuthProvider>{ui}</AuthProvider>
      </MemoryRouter>
    </QueryClientProvider>,
  );
}
